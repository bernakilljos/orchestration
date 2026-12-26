"""MoE 자동 입력 분류기 — 사용자 메시지 -> 최적 AI 자동 결정.

규칙 기반 (LLM 호출 X) — 빠르고 결정론적.
출력: {"ai": "claude|codex|gemini|haiku", "reason": "...", "task_type": "..."}
"""
import sys
import re
import json
from typing import Optional


# 분류 규칙 (정규식 + 우선순위)
# 2026-10-16 외부 감사 결함 #3 수정 — Codex 트리거 확장 (명시/3+파일/300줄+/반복/코드 리뷰)
RULES = [
    # 사용자 Codex 명시 (최우선) · 한글 조사 대응 (2026-10-16 R13 결함 수정)
    {
        "task_type": "codex_explicit",
        "ai": "codex",
        "patterns": [
            r"(?i:codex)\s*(?:로서|로(?!그)|으로|에게(?!서)|한테(?!서)|(?:를|을)?\s*시켜|써|보고(?!서|\s*(?:내용|결과|기록|로그)))(?P<tail2>[^.!\n]*)",   # 76차 D2: 꼬리 판정 없이 «codex로 하지 마·써도 돼?·할까요» 도 명시로 봄 → 질문·금지·이력·상태 꼬리면 아님   # 62차 D6: «codex 보고 내용»·«에게서 받은» 은 명시 아님 · «codex를 시켜»·«CODEX로» 는 명시   # 60차 D6 «codex 로그»·«codex 보고서» 오분류 · 61차 D6: 조사·어미 뒤(시켜서·로도·에게도)는 명시 유지   # 59차: «codex 로» 띄어쓰기도 명시 (종전엔 줄 수 규칙이 대신 잡음)
            r"(?:로|으로|시켜|써)\s*(?i:codex)",
            # 67차 D4: 뒤에 오는 명사를 하나씩 막는 목록 방식이 61·62·65차에 이어 4번째 재발(«실행 시간»·«호출 비용»·«실행한 적»·«실행 중») →
            #   동사 뒤가 시키는 말(해·하세요·하라·하고·해서·시켜·맡겨·부탁·받아·좀·문장 끝)일 때만 명시
            #   69차 R5: 시키는 말 목록이 좁아 HEAD 가 잡던 진짜 명시 13꼴(요청·진행·바람·할 것·합니다·하여·을 해·를 받아·돌려·ㄱㄱ·으로 가자)을 놓침(회귀)
            #   · «해봤어·해서 나온·하고 있는·하고 나서·받아본·좀 줄여·쉼표 뒤 질문» 은 이력·질문이라 제외
            #   71차 D1: 시키는 말 목록 방식이 5번째 재발(HEAD 가 잡던 명시 12꼴 누락 · «실행해도 돼?»·«검증해서 뭐 나왔어?» 질문 7꼴을 명시로)
            #   → 목록 대신 구조: 동사 뒤 구절(문장 끝까지)을 _codex_tail_is_order 가 판정 (질문·이력·상태 표지면 아님 · 명령·청유 어미 낱말이나 빈 구절이면 명시)
            r"(?i:codex)(?:\s*[를을]\s*|\s+)(?:실행|호출|구현|검증|리뷰|review|verify|dispatch)(?P<tail>[^.!\n]*)",
        ],
        "reason": "사용자가 Codex 명시 -> 즉시 Codex 위임 (orchestrator 자동 dispatch)",
    },
    # 코드 대량 구현 -> 고려 신호만 (59차 D12 · R337: 줄 수·파일 수·반복은 자동 위임 근거 아님 · Codex 는 위 «사용자 명시» 규칙만)
    {
        "task_type": "code_implementation",
        "ai": "claude",
        "patterns": [
            r"(\d{3,}|300\+|500\+|대량|batch)\s*(줄|line|file|파일)",
            r"(refactor|리팩토링|마이그레이션|migration)",
            r"(전체|모든|all)\s*(파일|file|폴더|directory).*(?:수정|편집|edit|update)",
            r"(3|4|5|여러|multiple)\s*(개|\+)?\s*(파일|file|페이지|page).*(?:구현|수정|작성|만들|생성)",
            r"(반복|repeat|동일한?)\s*(패턴|pattern|구현|작성|설정).*(?:×|x|여러)",
            r"(독립.*(?:리뷰|검증)|code\s*review|코드\s*리뷰)",
            r"(공통화|중앙화|dedupe|통합|리팩터).*(?:필요|해줘|작업|진행)",
        ],
        "reason": "규모·반복·공통화 신호 = Codex 고려 신호 (R337 · 자동 위임 X · 5축 판단 · 사용자가 Codex 를 명시하면 위임)",
    },
    # 장문/멀티모달 -> Gemini Flash
    {
        "task_type": "long_context_or_multimodal",
        "ai": "gemini",
        "patterns": [
            r"(>?500k|장문|long\s*context|전체\s*책|whole\s*book)",
            r"(이미지|image|pdf|docx)\s*(\d+\s*장|분석|analyze)",
            r"(영상|video|youtube)\s*(분석|요약)",
        ],
        "reason": "장문 (>500k 토큰) 또는 멀티모달 (이미지-PDF) -> Gemini Flash",
    },
    # 빠른 검증-점수-요약 -> Haiku
    {
        "task_type": "fast_verify_or_score",
        "ai": "haiku",
        "patterns": [
            r"(검증|verify|점수|score|판정|judge)\s*\d+\s*(건|개|item)",
            r"(빠른|fast|quick)\s*(요약|summarize)",
            r"(분류|classify|매칭|match|필터|filter)",
        ],
        "reason": "빠른 검증-점수-요약-분류 -> Haiku 4.5 + prompt cache 90%↓",
    },
    # 설계-복잡 추론-결정 -> Claude (default fallback)
]

DEFAULT = {
    "ai": "claude",
    "task_type": "design_or_complex_reasoning",
    "reason": "기본 — 설계-복잡 추론-결정-도구 호출은 Claude (Extended Thinking 1M ctx)",
}


# 71차 D1 → 73차 D1·D2: 동사 뒤 구절 판정 (구절 전체에서 결과·없·시간을 찾아 «실행해, 결과는 나중에» 의 위임을 지우던 것 → 첫 구절·첫 낱말만)
#   ① 첫 구절(쉼표·대시·괄호·쌍점 앞)에 질문 표지가 있으면 아님 ② 조사·부사를 건너뛴 첫 낱말이 이력(봤·본·했·된·던·있…)이면 아님
#   ③ 첫 낱말이 이어 주는 말(…서·…고·…여)이면 둘째 낱말도 이력인지 본다 («실행해서 나온 로그») ④ 첫 낱말이 시키는 말이면 명시
_CODEX_TAIL_QUESTION = re.compile(
    r"\?|어떻게|언제|어디|얼마|(?<![가-힣])뭐|(?<![가-힣])왜(?![가-힣])|무엇|(?<![가-힣])몇|괜찮|"
    r"(?:까요?|니|냐|나요|하나|는지|[한는된인]가요?)\s*$")   # 75차 #2: «할까요» (물음표 없는 질문)
# 75차 #1·#2: 첫 낱말이 그만두기(중지·취소·끄기…)나 상태 진술(느려요·비싸요·가능해…)이면 위임 지시가 아니다
_CODEX_TAIL_NOT_ORDER = re.compile(r"^(?:중지|중단|정지|취소|끄|꺼|멈|그만|해제|금지|느리|느려|빠르|빨라|비싸|비쌈|싸|가능|불가|어려|어렵|쉬워|쉽|"
                                   r"무거|무겁|가벼|오래|길어|이상|문제|에러|오류|실패|성공|끝났|"
                                   r"안돼|안되|못해|못하|돼요|되요|됐|좋|정확|많|적어|적네|맞|틀|비활성|종료|차단|막아|막지|끝내|닫|빼|제외)")   # 76차 D1
# 75차 #2b: «실행 후 결과 보여줘» 의 «후» 처럼 이어 주는 말이면 같은 구절의 마지막 낱말로 판정
# 78차 D-C1: «했으면 좋겠어»(바람) 는 시키는 말 · «…했었는데 다시 해줘» 는 이음말(는데·지만·니까) 뒤 마지막 구절로 판정
# 80차 R6-a: «리뷰 받았으면·맡겼으면·시켰으면 좋겠어» 를 놓침 → 위임 동사 활용형 추가
_CODEX_TAIL_WISH = re.compile(r"(?:했|하|해|돌렸|돌리|받았|받|맡겼|맡기|시켰|시키|넘겼|넘기|썼|써)으?면\s*(?:좋겠|해|싶|고맙|감사)")
# 79차 R2-a·b: «안 했으면 좋겠어»·«그만했으면 좋겠어»(금지 바람)·«했으면 좋겠다고 했잖아»(인용) 를 바람으로 봐 명시로 판정 →
#   바람 앞에 부정·그만두기가 있거나 바람 뒤가 «~다고»(인용) 면 바람으로 치지 않는다 (아래 일반 판정으로 넘어감)
_CODEX_WISH_NEG = re.compile(r"(?<![가-힣])안(?:\s|했|하|해|돌)|않|못|그만|중지|중단|정지|취소|멈|금지|해제")


# 80차 R6-b: 인용은 «~다고» 만 봐 «좋겠대·다며·다던데·다는·다 했잖아» 를 명시로 봄
_CODEX_WISH_QUOTE = re.compile(r"[가-힣]*?(?:다\s*(?:고|며|던|는|했|하|해|잖|그러(?:더|던|길|네|대|셨|시|잖))|다(?:더(?:라|군|래)|네(?:요)?(?![가-힣])|면서)|답(?:니다|디다|니까)|대|래|댔|랬)")   # 82차 D3: «다더라·다네·댔어» 인용 · 83차 #11: 더·네 는 붙여 쓸 때만(«좋겠다 네가 하지 말고»·«좋겠다 더는» = 바람) · #12: «다면서·답니다·다 그러더라» · 84차 D5: «다 그러면·그러고» 이음말은 인용 아님(그러더·던·길·네·대·셨·시·잖 만)


def _codex_wish(clause: str) -> bool:
    # 80차 R6-c: «좋겠지만 안 돼» 처럼 바람 뒤 이음말이 오면 마지막 구절 기준 (바람이 그 구절에 있을 때만)
    clause = _CODEX_TAIL_TURN.split(clause)[-1]
    m = _CODEX_TAIL_WISH.search(clause)
    return bool(m) and not _CODEX_WISH_NEG.search(clause[:m.end()]) and not _CODEX_WISH_QUOTE.match(clause[m.end():])


_CODEX_TAIL_TURN = re.compile(r"(?:는데|은데|지만|니까|으니)\s+")
_CODEX_TAIL_CONNECT = {"후", "뒤", "다음", "끝나면"}   # «해서·하고» 는 그 자체가 시키는 말 이음(기존 계약 «호출해서 검증»)
_CODEX_TAIL_HIST = re.compile(r"봤|(?<![가-힣])본|해본|[았었였]|했|됐|된|던|있|나온|생긴|(?<![가-힣])둔|하면|하는|해도|줄[이여]|없|않|말[고아]|^[안못]$|^마$")
# 시키는 말로 끝나는 낱말 (해·줘·요·자·라·기·고·아/어/여/려·켜·겨·서·망·람·다·것·김·가·봐·함·ㄱ) · 요청 명사 (필요·진행·요청·부탁·착수·개시·수행·please·ok·go)
_CODEX_TAIL_ORDER = re.compile(r"(?:[해줘요자라기고아어여려켜겨서망람다것김가봐함ㄱ]|필요|진행|요청|부탁|착수|개시|수행|please|ok|go)$", re.I)
_CODEX_TAIL_SKIP = {"을", "를", "으로", "로", "은", "는", "도", "좀", "한번", "바로", "지금", "먼저", "다시", "빨리", "얼른", "꼭"}


def _codex_tail_is_order(tail: str) -> bool:
    """동사 바로 뒤 첫 낱말(조사·부사 건너뜀)이 시키는 말일 때만 명시 · «실행 이력 보여줘» 처럼 명사가 끼면 명령은 그 명사에 걸린다 (62차 D6)."""
    clause = re.split(r"[,，—–;:(\[]|\s-\s", tail, maxsplit=1)[0].strip(" ·\t")
    if "?" not in tail and _codex_wish(clause):   # 78차 D-C1 · 79차 R2-a·b
        return True
    clause = _CODEX_TAIL_TURN.split(clause)[-1]
    if "?" in tail or _CODEX_TAIL_QUESTION.search(clause):   # 물음표는 문장 어디든 («codex 실행, 시간 얼마?»)
        return False
    words = [w for w in clause.split() if w not in _CODEX_TAIL_SKIP]
    if not words:
        return True
    w0 = words[0]
    if w0 in _CODEX_TAIL_CONNECT:
        rest = words[1:]
        return bool(rest) and not any(_CODEX_TAIL_HIST.search(w) or _CODEX_TAIL_NOT_ORDER.match(w) for w in rest) \
            and bool(_CODEX_TAIL_ORDER.search(rest[-1]))
    if _CODEX_TAIL_HIST.search(w0) or _CODEX_TAIL_NOT_ORDER.match(w0):
        return False
    if len(words) > 1:
        if w0.endswith(("서", "고", "여", "해", "아", "어")) and _CODEX_TAIL_HIST.search(words[1]):   # «실행해 봤어»·«해서 나온»
            return False
        if w0.endswith("할") and words[1].startswith("것"):                          # «실행할 것» (지시 문체)
            return True
        if w0.endswith("해야") and re.match(r"(?:함|한다|합니다|해)(?![가-힣])", words[1]):   # «실행 해야 함»
            return True
    return bool(_CODEX_TAIL_ORDER.search(w0))


def _codex_tail_not_refused(tail: str) -> bool:
    """76차 D2: «codex로·에게·써» 꼴은 뒤가 명사(«codex로 리뷰 받아»)여도 명시 · 질문·금지(«~지 마»)·이력·상태 꼬리만 아님."""
    clause = re.split(r"[,，—–;:(\[]|\s-\s", tail, maxsplit=1)[0].strip(" ·\t")
    if "?" in tail or _CODEX_TAIL_QUESTION.search(clause) or re.search(r"지\s*(?:마|말)", clause):
        return False
    if _codex_wish(clause):   # 78차 D-C1 · 79차 R2-a·b
        return True
    parts = _CODEX_TAIL_TURN.split(clause)
    if len(parts) > 1:
        # 79차 R2-c: «codex로 돌렸는데 로그 보여줘» 의 이음말 뒤는 Claude 에게 하는 다른 지시 → «codex 실행» 경로처럼
        #   이음말 뒤 첫 낱말이 시키는 말일 때만 명시 («…했었는데 다시 해줘» 는 명시 유지)
        words = [w for w in parts[-1].split() if w not in _CODEX_TAIL_SKIP]
        return bool(words) and not (_CODEX_TAIL_HIST.search(words[0]) or _CODEX_TAIL_NOT_ORDER.match(words[0])) \
            and bool(_CODEX_TAIL_ORDER.search(words[0]))
    clause = parts[-1]
    return not any(_CODEX_TAIL_HIST.search(w) or _CODEX_TAIL_NOT_ORDER.match(w)
                   for w in clause.split() if w not in _CODEX_TAIL_SKIP)


def _rule_match(pattern: str, message: str) -> bool:
    for m in re.finditer(pattern, message, re.IGNORECASE):
        g = m.groupdict()
        if "tail2" in g:
            if _codex_tail_not_refused(g["tail2"] or ""):
                return True
        elif "tail" not in g or _codex_tail_is_order(m.group("tail")):
            return True
    return False


def classify(message: str) -> dict:
    """사용자 메시지 -> AI 자동 분류."""
    for rule in RULES:
        for pattern in rule["patterns"]:
            if _rule_match(pattern, message):
                return {
                    "ai": rule["ai"],
                    "task_type": rule["task_type"],
                    "reason": rule["reason"],
                    "matched_pattern": pattern,
                }
    return {**DEFAULT, "matched_pattern": None}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        # stdin 또는 example
        if not sys.stdin.isatty():
            msg = sys.stdin.read().strip()
        else:
            print("usage: classify-task.py '<사용자 메시지>'")
            print("       또는 echo '메시지' | classify-task.py")
            sys.exit(2)
    else:
        msg = " ".join(sys.argv[1:])

    result = classify(msg)
    print(json.dumps(result, ensure_ascii=False, indent=2))
