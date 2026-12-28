"""12-22 사용자 «할 수 있는 걸 안 하고 못한다/미확인이라 함» — 증거 proactive_verification_gap_20261222.md.
재현: 하위 에이전트가 브라우저 시험 실패를 «원인 미확인 · 부하 탓 [추정]» 으로 보고 → 재현 없이 종료 · 혼자 돌려도 실패.
결함 ①: verify-subagent-confidence.sh 는 결과를 .result/.output/.response 에서 읽는데 실제 SubagentStop 입력엔 그 필드가 없다
         (12-22 subagent-last-payload.json 실측: agent_transcript_path 만 있음) → 검사가 한 번도 돌지 않았다.
결함 ②: «실패 + 원인 추정/미확인» 인데 다시 돌린 흔적이 없는 보고를 막는 장치가 없다.
결함 ③: PASS 판정 정규식 [OK] 가 문자 집합이라 O·K 한 글자만 있어도 PASS 로 봤다.
기대: 대화 기록에서 마지막 보고를 읽고 ②면 1회 종료 차단(이유 = 지금 단독 재현) · stop_hook_active 면 통과(무한 반복 X).
HOOK_SRC 로 다른 판(HEAD 사본)을 지정해 역검증."""
import json
import re
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("HOOK_SRC") or ROOT / ".claude" / "hooks" / "verify-subagent-confidence.sh")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _run(tmp_path, text, stop_active=False, order="시험 돌려"):
    (tmp_path / "plugins").mkdir(exist_ok=True)
    tp = tmp_path / "agent.jsonl"
    rows = [{"type": "user", "message": {"role": "user", "content": order}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}]
    tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    payload = {"hook_event_name": "SubagentStop", "agent_id": "a1", "agent_transcript_path": str(tp),
               "stop_hook_active": stop_active}
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload, ensure_ascii=False), capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=60)
    out = (r.stdout or "").strip()
    return json.loads(out) if out.startswith("{") else {}


UNPROVEN = "브라우저 시험 1개 실패했습니다. 원인은 확인하지 못했고 게이트 부하 탓으로 [추정]합니다."


def test_unproven_failure_blocks_stop_once(tmp_path):
    o = _run(tmp_path, UNPROVEN)
    assert o.get("decision") == "block" and "재현" in (o.get("reason") or ""), o


def test_no_infinite_block_when_stop_hook_active(tmp_path):
    assert _run(tmp_path, UNPROVEN, stop_active=True).get("decision") != "block"


def test_rerun_evidence_passes(tmp_path):
    t = UNPROVEN + " 같은 시험을 단독으로 3회 다시 돌려 2회 실패를 재현했고 오류 원문은 logs/x.txt 에 저장했습니다."
    assert _run(tmp_path, t).get("decision") != "block"


def test_plain_success_passes(tmp_path):
    assert _run(tmp_path, "시험 12개 모두 통과했습니다.").get("decision") != "block"


def test_ok_char_class_not_pass(tmp_path):
    """confidence 3 + 글자 'O' 만 있는 보고가 PASS 로 잡히면 안 된다 (종전 [OK] 문자 집합)."""
    o = _run(tmp_path, "Confidence 3 · 결과 Observed only")
    assert "PASS 라벨" not in json.dumps(o, ensure_ascii=False)


def test_block_reason_offers_path_for_execution_forbidden_review(tmp_path):
    """12-26 영역2 #3: 쓰기·실행 금지 점검 에이전트에 실행할 수 없는 repro 만 요구 → 같은 에이전트가 3분 새 2번 막힘.
    차단 안내에 «코드 읽기 판단(실행 안 함)» 으로 나눠 적는 대안이 있어야 한다."""
    o = _run(tmp_path, UNPROVEN, order="결함 점검 · 실행 금지 · 결과만 요약")
    assert "코드 읽기 판단(실행 안 함" in (o.get("reason") or "")


def test_alternative_not_offered_when_execution_allowed(tmp_path):
    """58차 결함 3: 실행할 수 있는 에이전트에 «지시서 금지» 대안을 주면 repro 회피를 정당화한다."""
    o = _run(tmp_path, UNPROVEN)
    assert (o.get("decision"), "코드 읽기 판단" in (o.get("reason") or "")) == ("block", False)

def _run_id(tmp_path, text, agent_id, order=None):
    (tmp_path / "plugins").mkdir(exist_ok=True)
    tp = tmp_path / ("agent_%d.jsonl" % abs(hash(agent_id)))
    rows = [{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}]
    if order:
        rows.insert(0, {"type": "user", "message": {"role": "user", "content": order}})
    tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    payload = {"hook_event_name": "SubagentStop", "agent_id": agent_id, "agent_transcript_path": str(tp), "stop_hook_active": False}
    r = subprocess.run([BASH, str(HOOK)], input=json.dumps(payload, ensure_ascii=False), capture_output=True,
                       text=True, encoding="utf-8", env=dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path)), timeout=60)
    return r.stdout.strip()


def test_same_agent_blocked_only_once_across_resumed_turns(tmp_path):
    """58차 결함 2: 첫 차단 뒤 메인이 말을 걸어 재개된 턴(stop_hook_active=false)에서 같은 에이전트가 다시 막히면 안 된다."""
    first = json.loads(_run_id(tmp_path, UNPROVEN, "ag1") or "{}").get("decision")
    second = json.loads(_run_id(tmp_path, UNPROVEN, "ag1") or "{}").get("decision")
    other = json.loads(_run_id(tmp_path, UNPROVEN, "ag2") or "{}").get("decision")
    assert (first, second, other) == ("block", None, "block")


def test_static_reading_tag_not_unproven(tmp_path):
    """58차 결함 1: 훅 안내대로 «코드 읽기 판단(실행 안 함)» 으로 적은 코드 경로 서술은 실행 실패가 아니다."""
    t = "| 1 | 카운터 쓰기 실패를 except pass 로 무시합니다. Stop 이 계속 막힐 수 있습니다 [추정] | 코드 읽기 판단(실행 안 함 · 지시서 금지) |"
    assert _run_id(tmp_path, t, "ag3", order="결함 점검 · 실행 금지 · 결과만 요약") == ""


def test_hostile_agent_id_single_json(tmp_path):
    out = _run_id(tmp_path, UNPROVEN, 'a"b\\c d/../x')
    assert list(json.loads(out)) == ["decision", "reason"]


FORBID_ORDER = "결함 점검 · 실행 금지 · 결과만 요약"
TAGGED = "| 1 | 쓰기 실패를 무시합니다 [추정] | 코드 읽기 판단(실행 안 함 · 지시서 금지) |"


def _dec(out):
    return json.loads(out or "{}").get("decision")


def test_59_d1_negated_rerun_same_line_still_blocked(tmp_path):
    """59차 D1: «실행하지 않았» 이 표기로 잡혀 «재실행하지 않았습니다» 줄이 통째로 빠지던 회귀."""
    t = "시험 1개 실패했습니다. 원인은 부하 탓으로 추정하며 재실행하지 않았습니다."
    assert _dec(_run_id(tmp_path, t, "d1", order=FORBID_ORDER)) == "block"


def test_59_d2_tag_does_not_exempt_agent_that_can_run(tmp_path):
    """59차 D2: 실행할 수 있는 에이전트가 표기 한 마디로 차단을 피하면 안 된다."""
    assert _dec(_run_id(tmp_path, TAGGED, "d2", order="시험 돌려서 원인 보고")) == "block"


@pytest.mark.parametrize("order,want", [
    ("코드 수정 금지 · 시험을 돌려서 원인 보고", False),          # D3: 수정 금지 ≠ 실행 금지
    ("수정하지 말고 시험도 실행하지 마세요", True),               # D4
    ("읽기 전용 점검", True),
])
def test_59_d3_d4_forbid_detection(tmp_path, order, want):
    o = json.loads(_run_id(tmp_path, UNPROVEN, "d34", order=order) or "{}")
    assert (o.get("decision"), "코드 읽기 판단" in (o.get("reason") or "")) == ("block", want)


def test_59_d5_similar_ids_do_not_share_marker(tmp_path):
    long_a, long_b = "a" * 90 + "1", "a" * 90 + "2"
    got = [_dec(_run_id(tmp_path, UNPROVEN, i)) for i in ("x.1", "x_1", long_a, long_b)]
    assert got == ["block"] * 4


def test_59_d6_marker_unwritable_does_not_block(tmp_path):
    """59차 D6: 표식을 못 쓰면 같은 에이전트를 매번 막게 된다 → 막지 않는다 (Stop 원장 검사와 같은 규칙)."""
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "state" / "subagent-unproven-blocked.d").write_text("x", encoding="utf-8")
    assert [_dec(_run_id(tmp_path, UNPROVEN, "d6")) for _ in range(2)] == [None, None]


def test_59_d7_pending_marker_only_blocks_again_once(tmp_path):
    """59차 D7: 차단 출력 전에 끊겨 대기 표식만 남으면 그 에이전트를 한 번도 안 막고 통과시키면 안 된다."""
    import hashlib
    d = tmp_path / ".claude" / "state" / "subagent-unproven-blocked.d"
    d.mkdir(parents=True)
    (d / (hashlib.sha1(b"d7").hexdigest() + ".pending")).write_text("", encoding="utf-8")
    assert [_dec(_run_id(tmp_path, UNPROVEN, "d7")) for _ in range(2)] == ["block", None]


def test_60_d1_stale_marker_cleanup_failure_still_blocks(tmp_path):
    """60차 D1: 하루 지난 표식 정리가 실패(읽기 전용)하면 set -e 로 훅이 끝나 차단이 안 나갔다."""
    import stat, time as _t
    d = tmp_path / ".claude" / "state" / "subagent-unproven-blocked.d"
    d.mkdir(parents=True)
    old = d / "old"
    old.write_text("", encoding="utf-8")
    os.utime(old, (_t.time() - 3 * 86400, _t.time() - 3 * 86400))
    os.chmod(old, stat.S_IREAD)
    try:
        assert _dec(_run_id(tmp_path, UNPROVEN, "d1x")) == "block"
    finally:
        if old.exists():                       # POSIX 는 읽기 전용 파일도 지워지므로(폴더 권한이 기준) 정리가 성공해 없을 수 있음
            os.chmod(old, stat.S_IWRITE | stat.S_IREAD)


def test_60_d2_guillemet_wrapped_tag_exempt_for_forbid_agent(tmp_path):
    """60차 D2: 안내 문구대로 «코드 읽기 판단(…)» 을 «» 째 적으면 따옴표 제거가 먼저 돌아 표기가 사라져 막혔다."""
    t = "| 1 | 쓰기 실패를 무시합니다 [추정] | «코드 읽기 판단(실행 안 함 · 지시서 금지)» |"
    assert _dec(_run_id(tmp_path, t, "d2x", order=FORBID_ORDER)) is None


def test_60_d3_write_ban_alone_is_not_execution_ban(tmp_path):
    """60차 D3: «저장소 쓰기 금지» 만 있는 지시서(시험은 돌릴 수 있음)의 에이전트가 표기로 차단을 피했다."""
    assert _dec(_run_id(tmp_path, TAGGED, "d3x", order="시험을 실행해 원인 보고 · 저장소 쓰기 금지")) == "block"


@pytest.mark.parametrize("tail", ["재실행 안 함.", "다시 돌려 보지 않았습니다.", "재실행은 생략했습니다."])
def test_60_d4_negated_rerun_variants_not_evidence(tmp_path, tail):
    t = "시험 1개 실패했습니다. 원인은 부하 탓으로 추정합니다. " + tail
    assert _dec(_run_id(tmp_path, t, "d4x" + str(len(tail)))) == "block"


@pytest.mark.parametrize("order", ["표적 시험은 돌려도 됩니다 · 운영 배포 실행 금지", "무거운 묶음은 돌리지 말고 표적만 실행"])
def test_61_d3_partial_ban_is_not_execution_ban(tmp_path, order):
    """61차 D3: 일부만 금지한 지시서(«운영 배포 실행 금지»·«무거운 묶음은 돌리지 말고»)를 실행 금지로 봐 표기만으로 통과했다."""
    assert _dec(_run_id(tmp_path, TAGGED, "d3p" + str(len(order)), order=order)) == "block"


@pytest.mark.parametrize("tail", ["재실행 못 함.", "재실행 미실시.", "재실행: 안 함."])
def test_61_d4_more_negated_rerun_variants(tmp_path, tail):
    t = "시험 1개 실패했습니다. 원인은 부하 탓으로 추정합니다. " + tail
    assert _dec(_run_id(tmp_path, t, "d4m" + str(len(tail)))) == "block"



TAGGED_62 = "| 1 | 쓰기 실패를 무시합니다 [추정] | 코드 읽기 판단(실행 안 함 · 지시서 금지) |"


@pytest.mark.parametrize("order", ["무거운 시험은 실행하지 말고 표적만 실행", "전체 시험은 실행 금지 · 표적 시험만 돌려",
                                   "브라우저 시험도 실행하지 마 · 단위 시험은 돌려"])
def test_62_d3_partial_test_ban_is_not_execution_ban(tmp_path, order):
    """62차 D3: «시험(은)» 대안에 구절 시작 조건이 없어 일부만 금지한 지시서도 실행 금지로 보고 표기만으로 차단을 피했다."""
    assert _run(tmp_path, TAGGED_62, order=order).get("decision") == "block"


def test_62_d3_whole_test_ban_still_execution_ban(tmp_path):
    assert _run(tmp_path, TAGGED_62, order="쓰기 금지 · 시험은 실행하지 마세요").get("decision") != "block"


@pytest.mark.parametrize("order", ["절대 실행하지 마세요", "쓰기 금지 · 아무것도 실행하지 마", "명령 실행 금지 · 코드만 읽어", "절대 시험 실행 금지"])
def test_65_whole_ban_with_leading_modifier_is_execution_ban(tmp_path, order):
    """65차 회귀: 62차 D3 로 구절 맨 앞만 보게 되면서 «절대·아무것도·명령» 이 앞에 붙은 전면 금지를 놓쳤다 (HEAD 는 잡음)."""
    assert _run(tmp_path, TAGGED_62, order=order).get("decision") != "block"


@pytest.mark.parametrize("tail", ["| 재실행 | 안 함 |", "재실행 여부: 안 함", "재실행 - 안 함", "재실행 X",
                                  "재실행 — 안 함", "재실행 ✕",   # 65차 4b: 긴 대시·✕
                                  # 67차 D5: 목록 방식 재발 → 구분 기호 묶음 뒤 부정 형태소
                                  "재실행 ❌", "재실행 (안 함)", "재실행 불가", "재실행 0회", "재실행 안 됨", "재실행 미수행",
                                  "재실행: 해당 없음", "재실행 → 안 함",
                                  # 69차 R6
                                  "재실행 불필요", "재실행 미실행", "재실행 안 돌림", "재실행 못 돌림", "재실행 여부: 아니오",
                                  "재실행 횟수: 0", "| 재실행 | - |", "재실행: N/A", "재실행: no", "재실행: 미시행",
                                  # 71차 D5: 칸 꼴은 값에 실제로 돌린 근거가 있을 때만
                                  "재실행: 아니요", "재실행: none", "재실행 미진행", "재실행: -", "재실행 여부: N",
                                  # 73차 D4: 예정·부정 값
                                  "재실행: 1회 예정", "재실행: 2회 필요", "재실행: 완료 안 됨", "재실행: 통과 못 할 듯", "재실행: 성공 여부 모름",
                                  "재실행: 실패 재현 안 해 봄",
                                  "재실행: 미정", "재실행: 보류", "재실행: 추후", "재실행: 나중에",   # 75차 #5
                                  "재실행: 2회 돌릴 예정", "재실행: 3회 실행 예정", "재실행: 3번째 시도 예정", "재실행: 3번 시도해 볼 것",   # 76차 D4
                                  "재실행: 1회도 안 함", "재실행: 1번도 안 돌림",   # 77차 R1-a
                                  "재실행 횟수: 1회도 없음", "재실행: 한 번도 없었음",   # 80차 R1-c
                                  "재실행: 재현 안 될 것 같음", "재실행: 재현 안 될 듯",
                                  "재실행: 재현 안 될 거 같음", "재실행: 재현 안 될 수도 있음", "재실행: 재현 안 될 거임", "재실행: 재현 안 될걸요",
                                  "재실행: 재현 안 됐을지도 모름", "재실행: 재현 안 될 수 있음", "재실행: 재현 될 가능성 높음",   # 83차 #9·#10
                                  "재실행: 재현 안 되는 거 같음", "재실행: 재현 안 됐을 거 같음",
                                  "재실행: 재현 안 됐을지 모름", "재실행: 재현 안 됐을 수도", "재실행: 재현 안 됐을걸",   # 84차 D4a·D4c 추측
                                  "재실행: 재현 안 됐나 봄", "재실행: 재현 됐는지 모르겠음", "재실행: 재현 안 됐을 것임", "재실행: 재현 안 됐을 확률 높음"])   # 82차 D2   # 77차 R1-b 추측
def test_62_d4_negated_rerun_table_forms_not_evidence(tail):
    """62차 D4: 표 칸·«여부:»·«-»·«X» 꼴의 «재실행 안 함» 을 재실행 흔적으로 셌다. RRC_SRC 로 옛 판 역검증."""
    import importlib.util
    src = os.environ.get("RRC_SRC") or str(ROOT / ".claude" / "scripts" / "lib" / "real_repair_chain.py")
    spec = importlib.util.spec_from_file_location("rrc_62d4", src)
    m = importlib.util.module_from_spec(spec)
    import sys
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    spec.loader.exec_module(m)
    t = "시험 1개 실패했습니다. 원인은 부하 탓으로 추정합니다.\n" + tail
    assert m.unproven_failure(t)["unproven"] is True


# 66차: 62차 D3 «구절 맨 앞만» 이 전면 금지 꼴을 놓치고(스테이징 판은 잡음) 새 오탐을 만들었다 → 넓게 잡고 꾸미는 말·실행 허락만 일부 금지
WHOLE_66 = ["결함 점검. 실행 금지", "결함 점검: 실행 금지", "| 실행 금지 |", "**실행 금지**", "쓰기/실행 금지", "쓰기와 실행 금지",
            "수정하지 말고 시험도 돌리지 마세요", "시험은 돌리지 마세요", "테스트도 실행하지 마세요", "아무 것도 실행하지 마",
            # 67차 D2·D2b: 실행 뒤 나열 · 허락 문구가 아닌 «은/만 실행»
            "실행·쓰기 금지", "실행 및 쓰기 금지", "쓰기도 실행도 금지", "실행 금지 · 이 판정은 실행 없이 코드 읽기로",
            "결함 점검 · 실행 금지 · 결과는 실행 순서대로 표로", "쓰기·실행 금지 · 실패 재현은 메인만 실행",
            "실행 일절 금지", "실행·쓰기·수정 금지", "실행 불가 · 코드 읽기만"]   # 69차 R2
PART_66 = ["무거운 시험은 돌리지 말고 브라우저 시험도 실행하지 마", "수정하지 않고 전체 시험은 실행 금지",
           "pytest 는 표적만 실행 · repro 쓰기 도구 금지", "읽기 전용 파일은 고치지 마 · 시험은 돌려", "운영 배포 실행 금지",
           # 69차 R2: 실행 허락
           "실행·쓰기 금지 · 단 시험은 표적 nodeid 만 실행해도 됨", "실행 금지 · 표적 시험은 돌려도 됨", "실행 금지 · 단 pytest 표적 실행은 허용"]


@pytest.mark.parametrize("order", WHOLE_66)
def test_66_whole_ban_forms_are_execution_ban(tmp_path, order):
    assert _run(tmp_path, TAGGED_62, order=order).get("decision") != "block"


@pytest.mark.parametrize("order", PART_66)
def test_66_partial_ban_or_run_allowed_is_not_execution_ban(tmp_path, order):
    assert _run(tmp_path, TAGGED_62, order=order).get("decision") == "block"


@pytest.mark.parametrize("text,warn", [("Confidence: 0.92 · 판정 PASS", False), ("confidence=0.3 PASS", True),
                                       ("confidence 34% PASS", True), ("confidence=34 safety=1458 PASS", False),
                                       ("confidence 9 · PASS", False), ("confidence 3 · PASS", True),
                                       # 68차 D1·D7: «/10» 분모 · 뒤쪽 정상 점수 · 긴 소수
                                       ("confidence 1.0/10 PASS", True), ("confidence 0.5/10 PASS", True),
                                       ("confidence 34 · confidence: 3 PASS", True), ("confidence 0.12345 PASS", True),
                                       # 69차 R3: «10점 만점»·범위 표기
                                       ("confidence: 1.0 (10점 만점) PASS", True), ("confidence (0~10): 8 PASS", False),
                                       # 72차 #1·#3: 범위 위 끝·N점 만점을 분모로
                                       ("신뢰도 (0~100): 30 PASS", True), ("신뢰도 (0~100): 85 PASS", False),
                                       ("confidence 0~1: 0.8 PASS", False), ("confidence: 3 (5점 만점) PASS", False),
                                       ("confidence: 2 (5점 만점) PASS", True),
                                       # 72차 #2: 범위만 있고 점수 없음 → 범위의 0 을 점수로 읽지 않음
                                       ("confidence (0~10): 미측정 PASS", False), ("confidence 0-10 척도에서 9 PASS", False),
                                       # 73차 D5: 소수 범위
                                       ("confidence (0.0~1.0): 0.9 · 판정 PASS", False), ("신뢰도 (0.0~10.0): 8.5 PASS", False),
                                       ("confidence (0.0~1.0): 0.3 PASS", True),
                                       # 74차 R1-a·b: 범위 구분자 – ～ to · 점 붙은 점수
                                       ("confidence (0–10): 8 PASS", False), ("confidence (0～10): 8 PASS", False),
                                       ("confidence (0 to 10): 8 PASS", False), ("confidence: 4점 (5점 만점) PASS", False),
                                       # 73차 D6: 범위가 값 뒤
                                       ("confidence: 3 (0~5) PASS", False), ("confidence: 2 (0~5) PASS", True),
                                       # 75차 #6·#7: 범위 안 낱말 · 띄어 쓴 분모
                                       ("confidence (0~10 척도): 3 PASS", True), ("confidence (0~10 척도): 8 PASS", False),
                                       ("confidence: 30 / 100 PASS", True), ("confidence: 3 / 5 PASS", False),
                                       ("confidence 4.4 PASS", False), ("confidence 3.2 PASS", True)])   # 76차 D7: 4 초과는 경고 아님
def test_confidence_score_scale_and_range(tmp_path, text, warn):
    """결함 점검 12-26 #9: 아무 숫자나 점수로 읽어 «0.92» 를 0 으로 봐 허위 PASS 위반 오탐 · 0~10 밖 숫자도 기록."""
    o = _run(tmp_path, text)
    assert ("PASS 라벨" in json.dumps(o, ensure_ascii=False)) is warn, o
    # 74차 R1-c: 경고 없음만 보면 훅이 죽거나 점수를 못 읽어도 통과 → 기록된 점수로 판정 근거까지 확인
    log = tmp_path / ".claude" / "logs" / "subagent-confidence.log"
    got = re.findall(r"agent=a1 confidence=(\d+)", log.read_text(encoding="utf-8")) if log.exists() else []
    if text in _NO_SCORE:
        assert got == [], got
    else:
        assert len(got) == 1 and (int(got[0]) <= 4) is warn, (got, o)


_NO_SCORE = {"confidence=34 safety=1458 PASS", "confidence (0~10): 미측정 PASS"}   # 0~10 밖·범위만 = 점수 아님(기록 없음)


@pytest.mark.parametrize("tail", ["| 재실행 | 0회 아님, 2회 |", "재실행 no-cache 로 3회", "재실행 횟수: 3", "재실행: 1회 통과",
                                  "재실행 결과: 3 passed", "재실행: 3회 (rc 1,1,1) · 재현 불가", "재현 불가 (3회 재실행 모두 통과)",
                                  # 73차 D3: 훅 안내 형식(판정어·rc·재현)을 지워 다시 막던 회귀
                                  "재실행 결과: DETERMINISTIC (rc 목록 1,1,1)", "재실행: rc=1 (같은 오류)", "재실행: 재현함",
                                  "재실행: 세 번 돌림", "| 시험 | 재실행 | 결과 |\n| a | 3회 | 실패 |", "재실행: 아니요. 이후 3회 단독 재실행 모두 실패",
                                  "재실행 결과: 재현 안 됨",
                                  # 75차 #4: 값에 실제로 돌린 횟수가 있으면 추정·예정이 섞여도 흔적
                                  "재실행: 3회 모두 실패 (원인 추정)", "재실행: 3회 돌림, 원인은 아직 모름",
                                  "재실행: 2회 완료(1회 더 예정)", "재실행 결과: 재현은 안 됨",
                                  # 76차 D3: 재현 결과의 부정은 돌려 본 결과
                                  "재실행 결과: 재현되지 않음", "재실행: 통과 (실패 재현 못 함)", "재실행 결과: 재현도 안 됨",
                                  # 78차 D-R1: 뒤 구절의 «더 필요» 가 앞에서 돌린 횟수를 지웠다
                                  "재실행: 2회 했고 1회 더 필요", "재실행: 3회 돌렸고 추가 실행 필요",
                                  # 80차 R1-a·R1-b: 재현 결과 뒤 추정·모름 · «하였고·하고» 꼴
                                  "재실행: 재현 안 돼서 원인 추정", "재실행: 재현 안 돼서 원인 모름", "재실행: 재현 안 돼서 보류",
                                  "재실행: 2회 하였고 1회 더 필요", "재실행: 2회 하고 1회 더 할 것",
                                  "재실행: 재현 안 됐고 원인 모름", "재실행: 재현 안 됐음, 원인 모름",
                                  "재실행: 재현 안 됐음 — 원인은 타이밍일 가능성", "재실행: 재현 안 됨, 원인은 경합일 듯"])   # 84차 D4b 원인 추정은 결과와 별개   # 82차 D1 과거형
def test_71_d5_real_rerun_field_is_evidence(tail):
    """71차 D5 반대 방향: 실제로 돌린 근거가 있는 재실행 표기는 흔적이다 (RRC_SRC 로 옛 판 역검증)."""
    import importlib.util
    src = os.environ.get("RRC_SRC") or str(ROOT / ".claude" / "scripts" / "lib" / "real_repair_chain.py")
    spec = importlib.util.spec_from_file_location("rrc_71d5", src)
    m = importlib.util.module_from_spec(spec)
    import sys
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    spec.loader.exec_module(m)
    t = "시험 1개 실패했습니다. 원인은 부하 탓으로 추정합니다.\n" + tail
    assert m.unproven_failure(t)["unproven"] is False
