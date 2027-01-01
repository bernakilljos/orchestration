"""12-23 실기록: 짧은 실행 지시가 «왜»·«몇»·«안해» 글자 때문에 조회·취소로 빠져 원장에 등록되지 않던 것.
사용자 원문 «너 제대로 개발 안하고있어.... 상으로 너 왜 개발 제대로 안하는지 증명해서 수정하고 보완하고 누락방지해» 가
status·skipped_non_exec 로 기록됐다 (.claude/logs/ledger-raw.jsonl 12-23 13:06:04) → Stop 원장 게이트가 이 지시를 추적하지 못함."""
import importlib.util
from pathlib import Path

P = Path(__file__).resolve().parents[2] / "hooks" / "prompt" / "ledger_auto_register.py"


def _m():
    spec = importlib.util.spec_from_file_location("lar_imp_20261223", P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_short_imperative_with_why_is_execute():
    m = _m()
    t = "너 제대로 개발 안하고있어.... 상으로 너 왜 개발 제대로 안하는지 증명해서 수정하고 보완하고 누락방지해"
    assert m._classify(t) == "execute"


def test_hara_go_ending_is_execute():
    m = _m()
    assert m._classify("그거 설계하라고") == "execute"


def test_variants_execute():
    m = _m()
    for t in ("왜 안 되는지 찾아서 고쳐", "몇 개 빠졌는지 보고 전부 보완해", "상태 보고 개발해줘"):
        assert m._classify(t) == "execute", t


def test_counterexamples_unchanged():
    m = _m()
    assert m._classify("왜 수정 안 했어") == "status"          # 질문 (명령형 끝 아님)
    assert m._classify("개발 그만해") == "cancel"               # 끝이 취소
    assert m._classify("수정하지 마") == "cancel"
    assert m._classify("자기개선 안해?") != "execute"           # 물음표 = 질문
    assert m._classify("몇개야 agent?") != "execute"
    assert m._classify("지금 뭐하는거야?") != "execute"
    assert m._classify("현황 보여줘") == "status"


def test_linking_ending_is_execute():
    """12-31: ledger-raw 9238·9239 행 등 실제 문구 — 이어 말하는 꼴로 끝난 지시가 원장에 안 올라갔다."""
    m = _m()
    for t in ("15건도 종결부탁하고", "chatgpt지시서도 얼로 확인해서 해결하고", "push하고", "전파하고", "10분마다 3개 하고",
              "판정도 올렸으니 확인해서 올려주고", "종결 지시서좀 보고 원장에 반영하고", "지금 긴급 지시서 확인해봐 결함 수정도하고",
              "나머지 건도 종결 부탁해", "이것도 종결 부탁드립니다.",
              "어떻게든 해결하고", "뭐가 문제인지 확인해서 해결하고", "왜인지 증명하고 수정하고",
              "끝까지 하고", "오늘 push까지 하고", "남은 거 하나 하고", "두 가지 하고", "평가 하고", "보안 감사 하고", "코드 감사하고",
              "감사하고 결함 고치고 push하고", "제안하고", "초안 하고", "색 바꿔주고", "이것도 봐주고", "메일 보내주고",
              "왜 느린지 확인해서 해결하고",
              "로그인계정도 부탁할께", "긴급지시서도 부탁할께", "제가 독립 판정오면 부탁해유", "이것도 부탁합니다",
              "전파할수있게도 만들고", "시험만 돌리고", "화면 고치고", "원격에 올리고", "결함 고쳐서 결과까지 알려주고"):
        assert m._classify(t) == "execute", t


def test_linking_ending_counterexamples():
    m = _m()
    for t in ("이거 우선 중지하고", "실험은 잠깐 보류하고", "그건 그만하고", "그건 아직 못하고", "아까 된다고 하고",
              "왜 자꾸 멈추고 이상하게 하고", "뭐 하고", "push하고?", "서버가 두 개고",
              "그거 가능할까 하고", "이게 맞나 하고", "되는 건가 하고", "수고하고", "피곤하고", "오늘은 여기까지 하고",
              "일단 대기하고", "잠깐 스탑하고", "보류 부탁해", "전파 중지 부탁해", "전파 중지 부탁할께",
              "늘 감사하고", "그건 안하고", "일단 멈춤 부탁", "그건 하지 말아주고", "더는 건드리지 말아 주고", "수고 많았고 감사하고", "설명만 부탁해",
              "진행상황 알려주고", "지금 상태 알려주고", "어디까지 됐는지 말해주고", "거기까지 하고", "왜 아직까지 이러고 하고", "뭐 이런 거지 같은 게 다 있나 싶고 하고"):
        assert m._classify(t) != "execute", t


def test_give_ending_is_execute():
    """12-31: ledger-raw 9350 행 등 실제 문구 — «(동사)줘»·«이거해» 로 끝난 지시가 원장에 안 올라갔다."""
    m = _m()
    for t in ("4단계까지 하는 지시서오면 그건 페이블돌려줘", "빨리 돌려줘", "이거해", "이것도 해", "블루투스좀 켜줘",
              "답변이 짧게 되는데 원인좀 찾아줘", "그러면 게이트 끝나고 push하고 문구줘", "왜 안 되는지 찾아줘",
              "마저 진행해", "마저 진행", "계속 진행하자", "이어서 해", "그건 페이블 돌려", "게이트 돌려줄래", "돌려봐줘", "한번 돌려봐 줘", "시험 돌려 봐줘",
              "문서 읽어 줘", "push 해", "커밋 해", "그거 처리해놔", "저거 해", "나머지도 해", "그거 적어둬", "껐다 켜줘ㅠㅠ"):
        assert m._classify(t) == "execute", t


def test_give_ending_counterexamples():
    m = _m()
    for t in ("알려줘", "지금 상태 보여줘", "잠깐 기다려줘", "그만 돌려줘", "왜 안 돌려줘", "하지 말아줘", "일단 멈춰줘", "이거 해?", "이거 돌려줘?",
              "오늘도 잘 부탁해 힘내줘", "나 좀 살려줘", "정신 좀 차려줘", "믿어줘", "내가 착각했어 잊어줘", "잠깐만 있어줘", "잠시만 시간 줘", "시간 좀 줘",
              "그냥 둬줘", "냅둬줘", "놔줘", "건드리지 말고 놔둬줘", "아니야 됐어 넘어가 줘", "의견 줘", "힌트 줘", "답 줘", "결과만 줘",
              "좀 쉬어줘", "오늘은 이만 접어줘", "잠깐 손 떼 줘", "내버려둬 줘", "그냥 나둬줘", "알려 좀 줘", "보여만 줘", "답 좀 줘", "답변 줘",
              "의견 좀 줘", "시간 좀 더 줘", "이거 언제 줘", "몇 개 줘", "진행상황 봐줘", "그냥 둬", "어떻게 돌려", "왜 계속 해"):
        assert m._classify(t) != "execute", t


def test_asking_why_not_done_is_not_cancel():
    """2027-01-01: «안해» 글자 때문에 안 한 것을 따지거나 묻는 말이 취소로 분류되던 것 (ledger-raw 실제 글)."""
    m = _m()
    got = {t: m._classify(t) for t in (
        "왜 일안해", "왜 개발 안해?", "판결 14종이래 왜 안해줘", "개발관제는 왜 디지털 트윈을 안해주는거야!!!", "push는 안해?",
        "이건 왜 안해주는건지 확인해줘", "개발은안해", "왜 또 해, 안해도돼", "그거 안해도돼?", "왜 불안해 그만해")}
    assert got == {
        "왜 일안해": "status", "왜 개발 안해?": "status", "판결 14종이래 왜 안해줘": "status",
        "개발관제는 왜 디지털 트윈을 안해주는거야!!!": "status", "push는 안해?": "question",
        "이건 왜 안해주는건지 확인해줘": "execute",                       # 이유를 확인하라는 지시
        "개발은안해": "cancel", "왜 또 해, 안해도돼": "cancel", "그거 안해도돼?": "cancel", "왜 불안해 그만해": "cancel"}


def test_real_cancel_after_why_word_stays_cancel():
    m = _m()
    for t in ("왜냐면 위험해서 배포는 안 해", "왜냐하면 오늘은 전파 안해", "왜 자꾸 그래 배포는 안 해"):
        assert m._classify(t) == "cancel", t


def test_noun_ending_an_request_is_execute():
    """2027-01-01: «제안해줘»·«보안해줘» 의 «안해» 글자 때문에 요청이 취소로 분류되던 것."""
    m = _m()
    for t in ("개선점 제안해줘", "보안해줘", "디자인 제안해봐", "초안 해줘", "대안 해봐", "삭제하지 말고 제안해줘"):
        assert m._classify(t) == "execute", t


def test_noun_ending_an_real_cancel_stays_cancel():
    m = _m()
    for t in ("삭제안해", "결제안해", "이제안해", "개선 제안해 주지 마", "수정 제안해 멈춰", "수정 제안해 금지",
              "코드 수정 제안할 필요 없어", "삭제 제안해도 소용없어", "배포 대안해서는 안돼", "보안 해제 배포 하지마"):
        assert m._classify(t) == "cancel", t


def test_why_do_it_dont_stays_cancel():
    """2027-01-01: «왜 해 안 해»(하지 말라는 말)가 이유를 묻는 말로 분류돼 취소가 안 되던 것."""
    m = _m()
    for t in ("배포는 왜 해 안 해", "왜 해 안 해", "왜 배포해 안 해", "왜 삭제해 안 해", "왜 회의해 안 해",
              "왜 그런지 모르겠지만 일단 배포는 안 해", "왜인지 몰라도 이번엔 push 안 해",
              "왜 실패했는지 알 때까지 배포 안 해", "왜 그런지 확인하기 전에는 삭제 안 해", "원인이 왜 그런지 나올 때까지 커밋 안 해"):
        assert m._classify(t) == "cancel", t
    for t in ("왜 내 말을 이해 안 해", "왜 요청에 대해 안 해주는 거야", "왜 아직도 이해 안 해줘", "왜 지금까지 안 해", "왜 아직까지도 안 해줘", "왜 전에 말한 거 안 해"):
        assert m._classify(t) != "cancel", t


def test_why_not_given_complaint_is_not_cancel():
    """2027-01-01 설계 검증 20회차: «왜 …지만·…때까지 안 해줘» 가 제외 조건 때문에 취소로 뒤집히던 것."""
    m = _m()
    for t in ("왜 여러 번 말했지만 안 해줘", "왜 끝날 때까지 안 해줘", "왜 부탁하기 전에는 안해줘"):
        assert m._classify(t) != "cancel", t
    for t in ("왜 그런지 모르겠지만 배포는 안 해줘도 돼", "왜 자꾸 그래 배포는 안 해줘도 돼",
              "왜 그런지 모르겠지만 배포는 안 해줘야 해", "왜 그런지 모르겠지만 push 안 해줘야 한다",
              "왜 그런지 모르겠지만 배포는 안 해줘 부탁해", "왜인지 몰라도 push는 안 해줘 부탁드려요"):
        assert m._classify(t) == "cancel", t
    for t in ("왜 삭제해 안 해줘", "왜 마음대로 해 안 해줘", "왜 말해 안 해줘"):
        assert m._classify(t) != "execute", t
