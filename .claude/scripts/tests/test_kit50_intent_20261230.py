"""12-30 사용자 지시 «키트 결함 50건» 1~4·14번 (.ai-collab/evidence/post-R375/kit_defects_50_20261230.md).

부정된 절을 시킨 일로 읽지 않는가 · 정상 지시는 그대로 실행·승인 대상인가 (양쪽을 함께 본다)."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402
import detect_repeat_request as rp  # noqa: E402
import detect_user_emotion as em  # noqa: E402
import ledger_auto_register as lg  # noqa: E402
import lookup_history as lh  # noqa: E402
import user_prompt_auto_planner as ap  # noqa: E402

TELL = ["DB 구조만 설명해줘, 수정은 하지마", "수정하지 말고 원인만 알려줘", "코드는 고치지 말고 설명만 해줘",
        "배포는 하지 말고 순서만 알려줘", "엑셀은 필요없어 표로만 답해줘", "파일 만들지 말고 말로 설명해줘.",
        "재고 화면 구조 설명해줘, 수정은 하지마", "보고서 구조만 설명해줘, 수정은 하지마", "수정하면 어떻게 되는지 설명만 해줘, 고치지는 마",
        "이 화면에서 뭐가 문제인지 설명해줘. 수정은 하지 말아줘", "구조 설명해줘, 건드리지 마", "설명만 해줘, 수정은 하지 않아도 돼", "수정은 하지마. 원인만 알려줄래"]
DO = ["테스트만 하지 말고 배포해줘", "까먹지 말고 고쳐줘", "버튼 색 수정해줘", "설명은 하지 말고 바로 수정해줘", "삭제하지 말고 숨김으로 바꿔줘",
      "로그인 오류 고쳐줘", "구조 설명해주고 수정해줘", "수정은 하지 말고 설명해줘. 그리고 시험은 추가해줘", "회원 화면 만들어줘", "README 오타 고쳐줘",
      "버그 고쳐놓고 삭제는 하지 말고 결과 알려줘", "수정한 다음 커밋은 하지 말고 알려줘",
      "커밋은 하지 말고 버그 고쳐서 알려줘", "설명은 필요 없고 로그인 오류 수정하고 알려줘", "테스트 필요 없고 바로 배포하고 결과 알려줘",
      "보고서는 필요 없고 코드 수정하고 나서 알려줘"]
OTHER = ["알림은 토스트 말고 배너로 알려줘", "에러 나면 팝업 메시지 말고 메일로 알려줘", "화면에 페이지 말고 팝업으로 알려줘"]      # «A 말고 B» = 고르기


@pytest.mark.parametrize("p", TELL)
def test_tell_only_is_not_execute(p):
    assert lg._classify(p) == "question"
    assert _common.is_tell_only(p)


@pytest.mark.parametrize("p", DO)
def test_real_work_stays_execute(p):
    assert lg._classify(p) == "execute"
    assert not _common.is_tell_only(p)


@pytest.mark.parametrize("p", OTHER)
def test_choosing_b_over_a_is_not_a_prohibition(p):
    assert not _common.is_tell_only(p) and lg._classify(p) != "question"


@pytest.mark.parametrize("p", [f"배포 {x} 바꿔줘" for x in ("버전", "브랜치", "주소", "도메인", "인스턴스", "토큰", "방식", "대상")])
def test_deploy_settings_still_need_approval(p):
    assert lg._needs_approval(p)


@pytest.mark.parametrize("p,want", [
    ("배포는 하지 말고 코드만 봐줘", "코드만 봐줘"), ("git push 하지마", ""), ("수정해줘", "수정해줘"),
    ("하지 마케팅 문구 고쳐줘", "하지 마케팅 문구 고쳐줘"), ("재고 없음 표시를 고쳐줘", "재고 없음 표시를 고쳐줘"),
    ("엑셀 파일 까먹지 말고 만들어줘", "엑셀 파일 까먹지 말고 만들어줘"), ("걱정하지 마", "걱정하지 마"),
    ("엑셀로 만들고 배포는 하지마", "엑셀로 만들고"), ("버그 고쳐놓고 삭제는 하지 말고 결과 알려줘", "버그 고쳐놓고  결과 알려줘")])
def test_active_text(p, want):
    assert _common.active_text(p) == want


@pytest.mark.parametrize("p", ["배포 버튼 색 바꿔줘", "배포 화면 글자 크기 키워줘", "배포 안내 문구 고쳐줘"])
def test_deploy_as_modifier_needs_no_approval(p):
    assert lg._needs_approval(p) == []


@pytest.mark.parametrize("p", [
    "배포해줘", "배포 진행해줘", "배포 서버 설정 바꿔줘", "버튼 색 바꿔서 배포해줘", "배포 버튼 색 바꿔줘 그리고 배포해줘", "배포 스크립트 실행해줘",
    "배포 좀 빨리 해줘", "테스트만 하지말라니까 배포해줘", "배포 버튼 색 바꾸고 운영 서버에 올려줘", "배포 빨리 고쳐줘", "배포본 삭제해줘", "배포 하고 색 바꿔줘", "배포 진행하고 문구 고쳐줘", "배포 돌리고 글자 크기 키워줘", "배포 해놓고 오타 고쳐줘", "배포 버튼 누르고 색 바꿔줘", "배포 버튼 데이터 삭제해줘"])
def test_real_deploy_still_needs_approval(p):
    assert lg._needs_approval(p)


def _ctx(root, **payload):
    c = _common.Ctx(json.dumps(payload, ensure_ascii=False))
    c.root = root
    return c


def test_planner_block_is_replaced_only_for_tell_only():
    tpl = ap.OUTPUT_TEMPLATE
    out = ap._tell_only_template(tpl)
    assert "2) 수정" in tpl and "2) 수정" not in out
    assert "[설명 요청]" in out and "[대상 확정 REQUIRED" in out
    json.loads(out)                                   # 훅 출력 형식이 깨지지 않음


@pytest.mark.parametrize("p,kit_word", [("짜증나는 버그네 다시 봐줘", "감지 시스템 강화"), ("디자인이 별로야", "plugins/design_"),
                                        ("왜 또 까먹었어", "hook 감지"), ("install 했어?", "kit 편집"),
                                        ("하드코딩 하지 말라고 했잖아", "대상 4갈래"), ("짜증나는 버그네", "plugins/exec_orch")])
def test_target_repo_gets_product_guidance(tmp_path, p, kit_word):
    assert kit_word in (em.run(_ctx(KIT, prompt=p)) or "")
    got = em.run(_ctx(tmp_path, prompt=p)) or ""
    assert got and kit_word not in got and "이 프로젝트" in got


def test_repeated_complaint_in_target_repo_points_to_product(tmp_path, monkeypatch):
    """결함 50건 4번: 같은 불만을 되풀이할 때도 전파 대상에는 훅·규칙을 고치라는 안내를 붙이지 않는다."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    p = "결제 화면 버튼 색이 계속 이상해 다시 봐줘"
    assert rp.run(_ctx(tmp_path, prompt=p)) is None
    got, kit = rp.run(_ctx(tmp_path, prompt=p)), rp.run(_ctx(KIT, prompt=p))
    assert "hook-rule-memory" in kit and "시스템 결함 신호" in kit
    assert "hook-rule-memory" not in got and "시스템 결함 신호" not in got and "이 프로젝트 제품" in got and "관련 룰" in got


def _hist(tmp_path, monkeypatch, rows):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    c = sqlite3.connect(st / "orca.db")
    c.execute("CREATE TABLE conversations (id INTEGER PRIMARY KEY, session_id TEXT, turn INTEGER, role TEXT, content TEXT)")
    c.execute("CREATE TABLE session_summary (session_id TEXT, summary TEXT, key_decisions TEXT, ended_at TEXT)")
    c.executemany("INSERT INTO conversations (session_id, turn, role, content) VALUES (?,?,?,?)", rows)
    c.commit()
    c.close()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)


Q = "결제 화면 오류 고쳐줘"


def test_current_input_not_returned_when_env_has_no_session(tmp_path, monkeypatch):
    _hist(tmp_path, monkeypatch, [("nowsess1", 1, "user", Q)])
    assert lh.run(_ctx(tmp_path, session_id="nowsess1", prompt=Q)) is None


def test_same_sentence_from_other_session_is_kept(tmp_path, monkeypatch):
    _hist(tmp_path, monkeypatch, [("oldsess1", 7, "user", Q), ("nowsess1", 1, "user", Q)])
    out = lh.run(_ctx(tmp_path, session_id="nowsess1", prompt=Q)) or ""
    assert "[oldsess1#7 user]" in out and "nowsess1" not in out


def test_without_any_session_id_only_last_row_is_dropped(tmp_path, monkeypatch):
    _hist(tmp_path, monkeypatch, [("oldsess1", 7, "user", Q), ("unknown", 1, "user", Q)])
    out = lh.run(_ctx(tmp_path, prompt=Q)) or ""
    assert "[oldsess1#7 user]" in out and "[unknown" not in out


CMD = {"전사본부 매출 정리해줘": "[회의/녹음]", "회의 화면 글로우 효과 넣어줘": "[회의/녹음]", "페이지 제목 오타 고쳐줘": "[결함 지적", "docs/a.md 맞춤법 고쳐줘": "[결함 지적",
       "음성 안내 텍스트 수정해줘": "[회의/녹음]", "오디오 설정 글로벌로 바꿔줘": "[회의/녹음]", "회의 화면 글로벌 메뉴 고쳐줘": "[회의/녹음]",
       "배포는 하지 말고 코드만 봐줘": "[install 언급]", "git push 하지마": "[배포 전]", "이미지는 만들지 말고 문구만 줘": "[미디어]",
       "엑셀은 필요없어 표로만 답해줘": "[문서 top4]", "회의실 예약 화면 만들어줘": "[회의/녹음]", "번역 기능 넣어줘": "[번역]",
       "녹음 버튼 추가해줘": "[미디어]", "예약 목록 화면 고쳐줘": "[스케줄·원격]",
       # 12번: 글로 된 회의 내용 정리에는 녹음 받아쓰기를 붙이지 않는다 · 13번: 지적이 아닌 단순 오타 수정에는 «같은 종류 전체» 를 붙이지 않는다
       "오늘 회의 내용 정리해줘": "[회의/녹음]", "어제 회의 결과 표로 정리해줘": "[회의/녹음]",
       "README 오타 고쳐줘": "[결함 지적", "주석 맞춤법 고쳐줘": "[결함 지적", "안내문 띄어쓰기 수정해줘": "[결함 지적",
       "이 문서 오타 좀 고쳐 주세요.": "[결함 지적", "README 의 오타를 수정해 줘": "[결함 지적", "오타 고쳐": "[결함 지적", "전사적 회의 결과 정리해줘": "[회의/녹음]",
       "지원금 받아써도 돼?": "[회의/녹음]", "mp3를 wav로 변환해줘": "[회의/녹음]", "음원 마스터링해줘": "[회의/녹음]", "화면 녹화해줘": "[회의/녹음]", "오디오 노이즈 제거해줘": "[회의/녹음]",
       "전사 시스템 고쳐줘": "[회의/녹음]", "전사 표준 정리해줘": "[회의/녹음]", "전사 차원 회의 자료 정리해줘": "[회의/녹음]",
       "README 오타 수정해줘": "[수정 지시]", "로그인 화면 오타 고쳐줘": "[결함 지적", "README.md 오타 고쳐줘": "[결함 지적", "README 오타 하나 고쳐줘": "[결함 지적",
       "README에 있는 오타 고쳐줘": "[결함 지적", "fastText 설정값 알려줘": "[회의/녹음]", "API 응답을 받아 적용해줘": "[회의/녹음]", "토큰을 받아 쓰는 함수 설명해줘": "[회의/녹음]",
       "README 오타 고쳐줘요": "[결함 지적", "lastTest 결과 보여줘": "[회의/녹음]"}


@pytest.mark.parametrize("p", CMD)
def test_no_command_for_negated_or_product_build(p):
    assert CMD[p] not in (em.run(_ctx(KIT, prompt=p)) or "")


@pytest.mark.parametrize("p,tag", [("이 문서 영어로 번역해줘", "[번역]"),
                                   *[(p, "[결함 지적") for p in ("니가 낸 오타 고쳐", "네가 만든 오타 고쳐줘", "니가 망친 맞춤법 고쳐", "너가 쓴 오타 고쳐줘", "당신이 낸 오타 고쳐줘", "Claude가 낸 오타 고쳐줘", "방금 만든 오타 고쳐줘",
                                                                 "네 오타 고쳐줘", "맨날 오타 고쳐줘", "왜케 오타 고쳐줘", "맨날 문서 오타 고쳐줘")],
                                   ("이 음성 파일 정리해줘", "[회의/녹음]"), ("음성 메모 요약해줘", "[회의/녹음]"), ("회의 받아써야 해", "[회의/녹음]"),
                                   ("회의 동영상 글로 옮겨줘", "[회의/녹음]"), ("회의 파일 타이핑해줘", "[회의/녹음]"), ("음성 파일 텍스트 변환해줘", "[회의/녹음]"), ("회의 녹음 정리해줘", "[회의/녹음]"), ("썸네일 이미지 만들어줘", "[미디어]"),
                                   ("엑셀로 만들어줘", "[문서 top4]"), ("테스트만 하지 말고 배포해줘", "[install 언급]"),
                                   ("짜증나게 하지말라니까 또 이래", "[짜증 감지]"), ("화면 수정 내역 엑셀로 정리해줘", "[문서 top4]"),
                                   ("버튼 추가하고 나서 git push 해줘", "[배포 전]"), ("API 추가했으니 보안 검사해줘", "[보안·QA top2]"),
                                   ("앱 수정한 것 영어로 번역해줘", "[번역]"), ("배포 잊지 말고 해줘", "[install 언급]"), ("수정하지 말라고 했는데 틀렸어", "[결함 지적"),
                                   ("회의 녹음 파일 받아써줘", "[회의/녹음]"), ("회의 음성 파일 정리해줘", "[회의/녹음]"), ("회의록 만들어줘", "[회의/녹음]"),
                                   ("이 화면 버튼이 안 맞아 고쳐줘", "[결함 지적"), ("로그인 오류 고쳐줘", "[결함 지적"),
                                   ("오타가 또 틀렸어 다 고쳐", "[결함 지적"), ("오타 때문에 화면이 깨져 고쳐줘", "[결함 지적"),
                                   ("오타랑 로그인 오류도 고쳐줘", "[결함 지적"), ("맞춤법하고 저장 안 되는 에러 고쳐줘", "[결함 지적"),
                                   ("띄어쓰기랑 화면 문제도 수정해줘", "[결함 지적"),
                                   ("오타 왜 안 고쳤어 다시 고쳐", "[결함 지적"), ("오타 아직도 남아 있어 다 고쳐", "[결함 지적"),
                                   ("맞춤법 지적했는데 또 빠졌네 고쳐줘", "[결함 지적"), ("오타난 SQL 때문에 저장이 안되네 고쳐", "[결함 지적"),
                                   ("회의 녹취 파일 받아써줘", "[회의/녹음]"), ("회의 녹취록 정리해줘", "[회의/녹음]"), ("어제 회의 녹화한 거 받아써줘", "[회의/녹음]"),
                                   ("회의 mp3 파일 정리해줘", "[회의/녹음]"), ("회의 전사해줘", "[회의/녹음]"), ("회의 받아썼던 파일 정리", "[회의/녹음]"), ("회의 오디오 텍스트로 바꿔줘", "[회의/녹음]"),
                                   ("맞춤법 검사기가 작동을 안 해 고쳐줘", "[결함 지적"), ("오타 검색이 먹통이야 고쳐줘", "[결함 지적"),
                                   ("README 오타 고치고 로그인 리다이렉트 고쳐줘", "[결함 지적"), ("오타 고치고 저장 버튼 색도 바꿔줘", "[결함 지적"),
                                   *[(f"{x} 오타 고쳐줘", "[결함 지적") for x in ("로그인 버튼 고치고", "로그인 고쳐줘,", "로그인 고쳐줘", "로그인 고쳐서", "결제 금액 계산 틀리는", "로그인 실패하는",
                                                                              "빌드 깨뜨리는", "안 나오는 화면", "누락된", "또", "같은", "모든", "여전히", "아직도", "이번에도", "또다시", "세 번째", "로그인 화면 결제 화면")],
                                   ("버튼 색 고쳐줘", "[수정 지시]"), ("회의 M4A 정리해줘", "[회의/녹음]"), ("회의 MP3 정리", "[회의/녹음]"),
                                   ("회의 음원 정리해줘", "[회의/녹음]"), ("이 파일 stt 돌려줘", "[회의/녹음]"), ("README.md. 오타 고쳐줘", "[결함 지적"), ("회의 속기 정리해줘", "[회의/녹음]"), ("이 음성 파일 텍스트로 바꿔줘", "[회의/녹음]"), ("wav 파일 받아써줘", "[회의/녹음]")])
def test_real_requests_keep_guidance(p, tag):
    assert tag in (em.run(_ctx(KIT, prompt=p)) or "")


def test_recall_line_keeps_quoted_description():
    """설명이 따옴표로 시작하면 «- (kw) \\» 만 나오던 것 — 값 전체를 그대로(JSON 글자 상태로) 싣는다."""
    text = json.dumps([{"description": '"빠르게" 는 쓰지 않기', "file": "a"}, {"description": "그냥", "file": "b"}], ensure_ascii=False, indent=2)
    got = ap._lines(ap._JSON_VALUE % "description", text, "kw", 3)
    assert [json.loads(f'"{g}"') for g in got] == ['- (kw) "빠르게" 는 쓰지 않기', "- (kw) 그냥"]


def test_planner_block_is_proportional():
    tpl = json.loads(ap.OUTPUT_TEMPLATE)["hookSpecificOutput"]["additionalContext"]
    block = tpl[tpl.index("[auto-planner ENFORCED]"):tpl.index("${GUIDE}")]
    assert len(block) < 320 and "전역" not in block and "답만" in block


def test_skill_suggestions_point_to_existing_things(tmp_path, monkeypatch):
    import re
    import suggest_skills as sg
    text = "".join(t for _r, _i, t in sg.TABLE)
    for cmd in re.findall(r"- /([a-z_-]+)", text):
        assert (KIT / ".claude" / "commands" / f"{cmd}.md").is_file(), cmd
    for d in re.findall(r"plugins/([a-z_*]+)/?", text):
        assert (KIT / "plugins" / d).is_dir(), d
    monkeypatch.setattr(sg, "append_text", lambda *a, **k: None)
    (tmp_path / "plugins").mkdir()

    def ask(p):
        c = _ctx(tmp_path, prompt=p, cwd="C:/git/deploy-excel")
        c.project_dir = str(tmp_path)
        c.has_plugins = lambda: True
        return sg.run(c) or ""
    assert "excel" in ask("엑셀로 정리해줘") and ask("엑셀은 필요없어") == "" and "excel" not in ask("엑셀 다운로드 버튼 추가해줘")
    assert ask("안녕") == ""                          # 폴더 이름의 글자로 추천하지 않음
