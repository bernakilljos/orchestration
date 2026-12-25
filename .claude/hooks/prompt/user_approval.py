"""사용자 승인 확정 — 실제 사용자 프롬프트에서만 approval-gate 승인·거부를 기록한다 (2026-11-08 P0-2).

UserPromptSubmit 은 사용자 입력뿐 아니라 AI 가 예약한 문구(ScheduleWakeup·CronCreate)가 실행될 때도 발생한다 (2026-12-10 실측 ·
종전 설명 «사용자 입력 때만» 은 사실과 달랐다) → 세션 기록에서 AI 가 예약한 문구와 같으면 승인·거부로 인정하지 않는다 (scheduled_by_agent).
프롬프트 전체가 '/approve <id>' 또는 '/reject <id> [사유]' 한 줄일 때만 인정한다
(붙여 넣은 문서·보고 안에 섞인 같은 문구는 전체 일치가 안 되므로 무시).
명령줄 approve/reject 는 approval-gate.py 에서 비활성, 도구 호출로 부르는 것은 approval_gate_detect 가 차단한다.
"""
from __future__ import annotations

import glob
import importlib.util
import json
import os
import re

_CMD = re.compile(r"/(approve|reject)[ \t]+((?:appr|push)-[A-Za-z0-9_.-]{1,64})(?:[ \t]+([^\r\n]{0,200}))?")


def _gate(ctx):
    path = os.path.join(ctx.project_dir, ".claude", "scripts", "approval-gate.py")
    spec = importlib.util.spec_from_file_location("_approval_gate_user", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 2026-12-01 사용자 지시 «앞으로 approve 중요하지만 지시하면» — 사용자가 직접 «지워» 라고 지시하면 그것을 승인으로 기록.
#   보수 조건(전부): 사용자 프롬프트 한 줄·80자 이하·'<' 없음(붙여 넣은 문서·알림 제외) · 삭제 의도 낱말 · 부정 표현 없음 ·
#   대기 승인 요청이 정확히 1건 · 그 요청이 data_loss · 30분 안에 생김. 기록 주체는 이 훅(사용자 프롬프트)뿐 — Claude 자기 승인 아님.
_DELETE_INTENT = re.compile(r"(지워|지우|삭제|없애|rm\b|delete)", re.I)
_NEGATION = re.compile(r"(지우지\s*마|삭제하지\s*마|없애지\s*마|하지\s*마|말고|금지|안\s*돼|안\s*된|보류|취소|멈춰|no\b|don'?t)", re.I)
_NL_MAX_LEN = 80
_NL_MAX_AGE = 1800
# 61차 P0: 삭제 낱말 포함만으로 승인하던 것 → 명확한 긍정 명령(문장 끝이 삭제 명령형)일 때만.
#   질문·인용·조건·부정(«않아도»·«안 해도»)·다른 대상(경로·파일 이름이 대기 명령에 없음)이면 승인 X.
_IMPERATIVE_END = re.compile(
    r"(지워|지워\s*줘|지워\s*주세요|지워요|지워라|지우세요|지워\s*버려|삭제\s*해|삭제\s*해\s*줘|삭제\s*해\s*주세요|삭제\s*하세요|"
    r"삭제\s*해요|삭제\s*하라|없애|없애\s*줘|없애\s*주세요|없애요|delete\s+it|delete)$", re.I)
_TRAILING = re.compile(r"[\s.!~ㅇㅋ^]+$")
_NOT_COMMAND = re.compile(
    r"(\?|？|어떻게|뭐|왜|무엇|어디|까$|나요|냐|니$|"                 # 질문
    r"[\"'“”‘’«»「」『』`]|라고|이라고|적혀|따르면|써\s*있|쓰여|"     # 인용
    r"하면|거면|면\s|경우|다면|려면|"                                   # 조건
    r"않|안\s*해도|안\s*지워|필요\s*없|하지\s*말|아니)", re.I)          # 부정
# 12-17 M02-09: 확장자 뒤 조사(«report.md를»)가 붙으면 \b 가 안 맞아 «대상 안 말함» 으로 보던 것 → 영문·숫자가 이어지지 않으면 이름 끝
_TARGET_TOKEN = re.compile(r"[\w.-]*[/\\][\w./\\-]*|[\w-]+\.[A-Za-z0-9]{1,8}(?![A-Za-z0-9])")
_PARTICLE = re.compile(r"(?:을|를|은|는|도|만|이|가)$")


def _same_targets(said: list, waiting: dict) -> bool:
    """12-17 M02-09 (독립 판정 8f06b91e): 말한 대상 집합 = 대기 명령의 대상 집합일 때만 승인. 종전은 명령 글자에 들어 있기만 하면
    통과해 «build.log» 가 «old-build.log.bak» 을, «tmp/a» 가 «tmp/abc»·«tmp/a 와 다른 폴더» 를 승인했다.
    같음 = 경로 전체 또는 «/» 경계의 뒷부분 일치 · 명령이 잘렸거나 대상을 확정할 수 없으면(연결·변수·와일드카드) 승인하지 않음(/approve 로)."""
    import shlex
    cmd = waiting.get("command_preview") or ""
    if waiting.get("command_truncated") or re.search(r"[;&|<>$`(){}*?\n]", cmd):
        return False
    try:
        words = shlex.split(cmd.replace("\\", "/"))[1:]
    except ValueError:
        return False

    def norm(x):
        x = x.lower().replace("\\", "/").rstrip("/")
        return x[2:] if x.startswith("./") else x
    targets = [norm(x) for x in words if not x.startswith("-")]

    def hit(tok, tgt):
        return any(t and (tgt == t or tgt.endswith("/" + t.lstrip("/"))) for t in {norm(tok), norm(_PARTICLE.sub("", tok))})
    return bool(targets) and all(any(hit(s, t) for t in targets) for s in said) and all(any(hit(s, t) for s in said) for t in targets)


def natural_approval_target(prompt: str, waiting: list, session: str = "") -> str | None:
    """자연어 삭제 지시를 승인으로 볼 대상 task_id (조건 미충족이면 None) — 판정만 (부작용 없음).
    R375 리뷰 P0 (2026-12-04 · 다른 세션 프로세스 종료 요청과 섞여 자연어 승인이 안 되던 것): 프롬프트의 세션 id 를 알면
    그 세션이 만든 대기 요청만 후보 (다른 세션·세션 기록 없는 옛 요청은 제외 = 명시 /approve 로만) · 모르면 종전대로 전체."""
    p = (prompt or "").strip()
    if not p or "\n" in p or "<" in p or len(p) > _NL_MAX_LEN or p.startswith("/"):
        return None
    if not _DELETE_INTENT.search(p) or _NEGATION.search(p) or _NOT_COMMAND.search(p):
        return None
    if not _IMPERATIVE_END.search(_TRAILING.sub("", p)):
        return None                                   # 문장 끝이 삭제 명령형이 아님 (서술·인용·질문) → 모호 = 승인 X
    if not session:
        return None   # R375 리뷰(34d592e7 표적): 세션을 모르면 다른 세션 요청 1건이 후보가 될 수 있어 자연어 승인 안 함 (명시 /approve 만)
    waiting = [w for w in waiting if w.get("session") == session]
    if len(waiting) != 1:
        return None
    w = waiting[0]
    if w.get("category") != "data_loss" or not (0 <= int(w.get("age_sec") or 0) <= _NL_MAX_AGE):
        return None
    said = _TARGET_TOKEN.findall(p)                   # 대상을 말했으면 대기 명령의 대상과 일치해야 함
    if said and not _same_targets(said, w):
        return None
    return w.get("task_id") or None


_SCHEDULERS = ("ScheduleWakeup", "CronCreate")


def _scheduler_lines(path: str):
    """예약 도구 이름이 든 줄만 (판정은 호출부 그대로) — 12-23 승인어 훅 12초 초과(12,004ms) [확인]:
    이 세션 기록 76파일·249MB 를 줄마다 글자로 풀어 읽어 한가할 때도 3.4초 · 부하 중 상한 초과 → 승인 기록 버림.
    캐시 없이(승인 경로는 조작 가능한 캐시를 쓰지 않음) 바이트에서 이름 위치만 찾아 그 줄만 풀어 준다.
    읽기 실패는 OSError 그대로 (호출부 fail closed)."""
    import mmap
    with open(path, "rb") as f:
        if os.fstat(f.fileno()).st_size == 0:
            return
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            starts = set()
            for name in _SCHEDULERS:
                key, i = name.encode("utf-8"), 0
                while True:
                    i = mm.find(key, i)
                    if i < 0:
                        break
                    st = mm.rfind(b"\n", 0, i) + 1
                    en = mm.find(b"\n", i)
                    en = len(mm) if en < 0 else en
                    if st not in starts:
                        starts.add(st)
                        yield mm[st:en].decode("utf-8", errors="replace")
                    i = en + 1


def scheduled_by_agent(prompt: str, transcript: str, project_dir: str = "") -> bool:
    """이 프롬프트가 AI 가 예약 도구로 넣은 문구인가 (본 대화·하위 작업 기록의 도구 호출 + 저장된 예약 파일 대조).
    기록 경로를 받았는데 읽지 못하면 True = 인정 안 함 (fail closed)."""
    want = " ".join((prompt or "").split())
    saved = os.path.join(project_dir or "", ".claude", "scheduled_tasks.json")
    try:
        if project_dir and os.path.isfile(saved):
            with open(saved, encoding="utf-8") as f:
                stack = [json.load(f)]
            while stack:
                v = stack.pop()
                if isinstance(v, str) and " ".join(v.split()) == want:
                    return True
                stack.extend(v.values() if isinstance(v, dict) else v if isinstance(v, list) else ())
        if not transcript:
            return True          # 검토 f48ff9d4 (12-10): 출처를 확인할 기록이 없음 = 사람 입력의 근거 아님
        for path in [transcript, *glob.glob(os.path.join(glob.escape(os.path.splitext(transcript)[0]), "subagents", "**", "*.jsonl"), recursive=True)]:
            for line in _scheduler_lines(path):
                    if '"tool_use"' not in line or not any(s in line for s in _SCHEDULERS):
                        continue
                    try:
                        blocks = (json.loads(line).get("message") or {}).get("content")
                    except (ValueError, AttributeError):
                        continue
                    for b in blocks if isinstance(blocks, list) else ():
                        if (isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in _SCHEDULERS
                                and " ".join(str((b.get("input") or {}).get("prompt") or "").split()) == want):
                            return True
    except (OSError, ValueError):
        return True
    return False


_REFUSED = "[사용자 승인] 처리 안 됨 — AI 가 예약한 문구이거나 세션 기록을 확인할 수 없음 (사람이 직접 입력한 것만 인정)"


# 2026-12-18 R375 P0 (f6bd1983 2번 · S1): 사용자 정의 승인어 — 프롬프트 전체가 이 낱말 하나(앞뒤 공백·마침 부호만)일 때만 명시 승인.
#   질문(«?»)·부정(«하지 마»)·인용·붙여 넣은 글·다른 말이 섞인 문장은 전체 일치가 안 돼 승인 아님.
#   범위 = 이 프롬프트의 세션이 만든 30분 안 대기 요청 전부 (종류 제한 없음) · 대기 요청이 없으면 아무것도 승인하지 않는다
#   (12-18 원안: 미래 불특정 작업의 상시 권한 아님 · S4 → 12-24 사용자 결정으로 S4 폐기: 승인어 단독 입력 = 이 세션 위임 켜짐 ·
#   이후 새 요청은 approval_gate_detect.delegation_active 가 묻지 않고 승인 · 끄기 = is_delegation_off). 범위 지문·1회 소비·감사 기록은 그대로.
# 12-22 e108e6c0 (사용자 긴급 «승인 비밀 문구 출력 금지»): 승인어 원문을 소스·안내·시험에 두지 않는다 — sha256(앞뒤 공백·마침 부호를 뗀 글) 대조만.
#   바꾸기(사용자만): `python .claude/hooks/prompt/user_approval.py set-word` (입력 숨김 · 해시만 .claude/state/approval-word.sha256 에 저장 · 값 출력 없음)
#   또는 환경 변수 ORCH_APPROVAL_WORD_SHA256 (64자리 hex). 덮어쓰기 값이 형식에 안 맞으면 어떤 글도 승인어로 보지 않는다 (fail closed).
# 12-23 사용자 «공개 레포에 드러나니 해결»: 기본 해시를 소스에 두지 않는다 (솔트 없는 짧은 낱말 해시는 사전 대입으로 역산 가능) —
#   승인어 해시는 PC별 로컬 파일(.claude/state/approval-word.sha256 · git 제외) 또는 ORCH_APPROVAL_WORD_SHA256 에만 · 없으면 승인어 없음(fail closed)
#   새 PC: `python .claude/hooks/prompt/user_approval.py set-word` 한 번 (입력 숨김) · 옛 해시는 git 이력에 남아 있으니 승인어 교체를 권장
_DEFAULT_WORD_SHA256 = ""
_WORD_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "state", "approval-word.sha256")
_WORD_EDGE = re.compile(r"^[\s.!~,。]+|[\s.!~,。]+$")
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _word_sha256() -> str:
    """대조할 승인어 해시 · 덮어쓰기(환경 변수 > 로컬 파일)가 있는데 형식이 틀리면 "" (= 승인어 없음)."""
    v = (os.environ.get("ORCH_APPROVAL_WORD_SHA256") or "").strip().lower()
    if not v:
        try:
            with open(_WORD_FILE, encoding="utf-8") as f:
                v = f.read().strip().lower()
        except FileNotFoundError:
            return _DEFAULT_WORD_SHA256     # 로컬 파일 없음 = 승인어 없음 ("" · 12-23 소스 기본 해시 제거)
        except (OSError, ValueError):
            # 12-22 e108e6c0 보완: 파일이 있는데 못 읽음(권한·폴더·인코딩 손상) = 교체 의도가 있었으나 확인 불가 → 승인어 없음 (fail closed)
            #   (종전: OSError 전체를 «파일 없음» 과 같이 기본 해시로 되돌림 · UnicodeDecodeError 는 잡지 않아 훅 예외)
            return ""
    return v if _HEX64.fullmatch(v) else ""


def is_approval_word(text: str) -> bool:
    """글 전체가 승인어 단독인가 (게이트의 human_approval_seen 도 이 판정을 그대로 쓴다 · 정본 1곳)."""
    if not text or "\n" in text.strip():
        return False
    core, target = _WORD_EDGE.sub("", text), _word_sha256()
    if not core or not target:
        return False
    import hashlib
    import hmac
    return hmac.compare_digest(hashlib.sha256(core.encode("utf-8")).hexdigest(), target)


def _approve_by_word(ctx, prompt: str):
    sid = ctx.field("session_id") or ""
    if not sid or scheduled_by_agent(prompt, ctx.field("transcript_path"), ctx.project_dir):
        return _REFUSED
    gate = _gate(ctx)
    try:
        mine = [w for w in gate.list_waiting()
                if w.get("session") == sid and 0 <= int(w.get("age_sec") or 0) <= _NL_MAX_AGE and w.get("task_id")]
    except Exception:  # noqa: BLE001 — 목록 조회 실패 = 승인 기록 안 함 (fail closed)
        return f"[사용자 승인] 승인어 처리 안 됨 — 대기 요청 목록을 읽지 못함"
    if not mine:
        return (f"[사용자 승인] 승인어 — 이 세션이 만든 {_NL_MAX_AGE // 60}분 안 대기 요청이 없어 승인한 것이 없음 (지금 기준). "
                "12-24 사용자 결정으로 앞으로 생길 요청은 위임 모드가 묻지 않고 자동 승인한다 (위임 해제로 끔).")
    done, failed = [], []
    for w in mine:
        res = gate.approve(w["task_id"], gate.USER_APPROVER)
        (failed if res.get("error") else done).append(w["task_id"])
    msg = (f"[사용자 승인] 승인어 직접 입력 — 이 세션 대기 요청 {len(done)}건 승인 기록됨: {', '.join(done) or '-'}. "
           f"각 요청의 원래 명령을 같은 폴더에서 {gate.APPROVAL_TTL_SEC // 60}분 안 1회씩 실행 가능 (스크립트 내용·올라갈 커밋이 바뀌면 재승인). "
           "Claude 는 approval-gate approve 를 다시 실행하지 않는다.")
    if failed:
        msg += f" 처리 안 됨: {', '.join(failed)}"
    return msg


# 12-24 감사 #8: «위임 해제» 정확한 꼴만 받아 «위임 해제해»·«위임 꺼줘» 는 안 꺼지고 알림도 없던 것 → 끄는 쪽은 안전한 방향이라 넓게
#   (위임 + 해제·끄기·중지·그만·취소 · 짧은 어미) · 부정(«하지 마»·«말고»·«않») 은 제외 · 판정 정본 1곳 (approval_gate_detect 도 이것을 쓴다)
_DELEGATION_OFF = re.compile(r"\s*(?:승인어\s*)?위임\s*(?:모드\s*)?(?:해제|꺼|끄|끔|중지|중단|그만|취소|off)[가-힣\s.!~]{0,8}", re.I)
# 12-24 임시 검토자 R1134 3번 보완 8: «위임» 과 끄는 말이 한 입력에 같이 있으면 끈다 (조사·순서·띄어쓰기 무관 · «위임을 꺼줘»·«꺼줘 위임»)
#   끄는 말 = 해제·꺼·끄·끔·끝·종료·중지·중단·멈춰·멈추·그만·취소·off · 종전 «위임 바로 뒤» 만 받아 조사가 끼면 안 꺼졌다
_DELEGATION_WORD = re.compile(r"위임")
_DELEGATION_OFF_ANY = re.compile(r"해제|꺼|끄|끔|끝|종료|중지|중단|멈춰|멈추|그만|취소|\boff\b", re.I)
_DELEGATION_OFF_NEG = re.compile(r"(하지\s*마|말고|않|안\s*해|금지|\?|？)")
# 12-25 보완 a(2차): 끄는 말 바로 뒤(어미 2자 이내)·바로 앞(«안») 에 붙은 부정·질문만 — 쉼표·마침표를 넘어가지 않음
_DELEGATION_NEG_AFTER = re.compile(r"[가-힣]{0,2}\s*(?:하지\s*(?:마|말)|말고|말아|금지|않|안\s*(?:돼|됨|할|해))|[가-힣\s]{0,4}[?？]")
_DELEGATION_NEG_BEFORE = re.compile(r"안\s*$")


def is_delegation_off(text: str) -> bool:
    t = (text or "").strip()
    # 끄는 쪽은 안전한 방향 → 다른 지시가 붙은 문장(«위임 해제하고 배포도 해줘»)도 끈다 · 단 부정·질문·붙여 넣은 글(<)은 제외
    if not t or len(t) > 300 or "<" in t:
        return False
    # 12-25 임시 검토자 보완 a: 부정·질문을 입력 전체에서 찾아 «위임 해제해줘. 삭제는 하지 마»·«위임 해제. 지금 상태는 어때?» 가
    #   뒤 문장 때문에 안 꺼졌다. 1차(문장 단위)는 «위임 해제해, 배포는 금지» 처럼 같은 문장 안 다른 말의 부정에 또 걸렸다 (검토자 확인) →
    #   2차: «끄는 말에 직접 붙은» 부정·질문만 본다 (해제하지 마 · 끄지 말고 · 안 꺼 · 해제 금지 · 해제할까?) ·
    #   끄는 말 가운데 부정이 붙지 않은 것이 하나라도 있으면 끈다 · «위임» 낱말은 입력 어딘가에 있어야 한다
    if not _DELEGATION_WORD.search(t):
        return False
    for m in _DELEGATION_OFF_ANY.finditer(t):
        if _DELEGATION_NEG_AFTER.match(t[m.end():m.end() + 12]) or _DELEGATION_NEG_BEFORE.search(t[max(0, m.start() - 4):m.start()]):
            continue
        return True
    return False
_DELEGATION_ON_MSG = (" · [위임 켜짐] 이 세션에서 앞으로 생기는 승인 요청은 묻지 않고 자동 승인된다 (기한 300,000,000시간 · "
                      "끄기 = «위임 해제» 단독 입력 · 고정 차단 꼴과 Claude Code 자체 권한 검사는 별개)")


def _delegation_marker(ctx, on: bool) -> None:
    """상태줄 표시용 표식 (12-24 사용자 «위임 중 표시») — 보안 판정 근거 아님 (근거는 세션 기록 · approval_gate_detect.delegation_active).
    실패해도 승인 처리에 영향 없음."""
    try:
        import time as _t
        sid = ctx.field("session_id") or ""
        # 12-24 22:2x: 승인 DB·승인 기록과 같은 루트 (approval_gate_detect._gate_log_dir R270 과 같은 규칙) — 시험이 DB 만
        #   ORCHESTRATION_ROOT(임시)로 돌리고 project_dir 는 실제 kit 이라 운영 상태 폴더에 시험 표식 8개(sA·s-secret 등)가 남던 것 ·
        #   평상시(변수 없음 · 운영 설정·스크립트 어디에도 이 값을 정하지 않음) 경로는 그대로 = 상태줄이 읽는 작업 폴더
        _alt = os.environ.get("ORCHESTRATION_ROOT")
        d = os.path.join(_alt or ctx.project_dir, ".claude", "state")
        os.makedirs(d, exist_ok=True)
        # 12-24 R1134 3번 보완 12: 세션별 파일 (종전 1개 파일을 모든 세션 상태줄이 읽어 A 가 켜면 B 에도 «위임 중») ·
        #   임시 이름 → 이름 바꾸기 (강제 종료 때 반쯤 쓴 표식이 본 파일에 남지 않음)
        dst = os.path.join(d, "delegation-display-%s.json" % (sid[:8] or "nosess"))
        # 임시 이름 = <파일>.<pid>.tmp (cleanup-pollution.sh 8절 «state *.tmp 3일+» 가 잡는 꼴 · 종전 .tmp<pid> 는 정리 규칙 밖)
        tmp = "%s.%d.tmp" % (dst, os.getpid())
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"on": bool(on), "session": sid[:8], "ts": int(_t.time())}, f)
            os.replace(tmp, dst)
        except BaseException:
            try:
                os.remove(tmp)                  # 예외 = 반쯤 쓴 임시 파일 남기지 않음 (본 파일은 그대로)
            except OSError:
                pass
            raise
    except Exception:  # noqa: BLE001 — 표시용 · 실패는 무시
        pass


def run(ctx):
    prompt = (ctx.field("user_prompt", "prompt") or "").strip()
    if not ctx.has_plugins():
        # 12-24 사용자 «plugins 없어 건너뛰면 반드시 알림»: 승인어를 쳤는데 키트 폴더가 아니면 조용히 넘기지 않는다
        return "[사용자 승인] 승인어 처리 불가: 키트 폴더 아님 (plugins/ 없음)" if is_approval_word(prompt) else None
    m = _CMD.fullmatch(prompt)
    if not m:
        if is_approval_word(prompt):
            msg = _approve_by_word(ctx, prompt)
            if msg == _REFUSED:
                return msg
            _delegation_marker(ctx, True)
            return msg + _DELEGATION_ON_MSG
        if is_delegation_off(prompt):
            _delegation_marker(ctx, False)
            return "[사용자 승인] [위임 꺼짐] 이 세션의 승인어 위임 해제 — 다음 승인 요청부터 다시 묻는다 (승인어 또는 /approve <번호>)"
        if not _DELETE_INTENT.search(prompt):
            return None
        gate = _gate(ctx)
        try:
            tid = natural_approval_target(prompt, gate.list_waiting(), ctx.field("session_id"))
        except Exception:  # noqa: BLE001 — 목록 조회 실패 = 승인 기록 안 함 (fail closed)
            return None
        if not tid:
            return None
        if scheduled_by_agent(prompt, ctx.field("transcript_path"), ctx.project_dir):
            return _REFUSED
        res = gate.approve(tid, gate.USER_APPROVER)
        if res.get("error"):
            return f"[사용자 승인] {tid} 처리 안 됨 — {res['error']}"
        return (f"[사용자 승인] {tid} 승인 기록됨 (사용자 직접 삭제 지시 «{prompt[:40]}» · 대기 요청 1건). 같은 명령·같은 폴더에서 "
                f"{gate.APPROVAL_TTL_SEC // 60}분 안 1회 실행 가능. Claude 는 approval-gate approve 를 다시 실행하지 않는다.")
    action, task_id, reason = m.group(1), m.group(2), (m.group(3) or "").strip()
    if action == "approve" and reason:
        return None   # /approve 뒤 추가 문구 = 사람 확인 문장 아님 → 인정 X
    if scheduled_by_agent(prompt, ctx.field("transcript_path"), ctx.project_dir):
        return _REFUSED
    gate = _gate(ctx)
    if action == "approve":
        res = gate.approve(task_id, gate.USER_APPROVER)
    else:
        res = gate.reject(task_id, gate.USER_APPROVER, reason)
    if res.get("error"):
        return f"[사용자 승인] {task_id} 처리 안 됨 — {res['error']}"
    if action == "approve":
        return (f"[사용자 승인] {task_id} 승인 기록됨 (사용자 프롬프트). 같은 명령·같은 폴더에서 {gate.APPROVAL_TTL_SEC // 60}분 안 1회 실행 가능. "
                "Claude 는 approval-gate approve 를 다시 실행하지 않는다.")
    return f"[사용자 승인] {task_id} 거부 기록됨 (사유: {reason or '-'})."


def _set_word() -> int:
    """사용자 전용: 승인어 바꾸기 — 입력은 화면에 안 보이고 값은 저장·출력하지 않는다 (해시만 로컬 state 에 · git 제외)."""
    import getpass
    import hashlib
    a = getpass.getpass("새 승인어 (화면에 안 보임): ").strip()
    b = getpass.getpass("한 번 더: ").strip()
    core = _WORD_EDGE.sub("", a)
    if not core or a != b or "\n" in core:
        print("변경 안 함 — 비었거나 두 입력이 다름")
        return 1
    os.makedirs(os.path.dirname(_WORD_FILE), exist_ok=True)
    with open(_WORD_FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(hashlib.sha256(core.encode("utf-8")).hexdigest() + "\n")
    print("승인어 변경됨 (값은 출력·기록하지 않음 · 해시만 로컬 저장)")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_set_word() if sys.argv[1:] == ["set-word"] else 2)
