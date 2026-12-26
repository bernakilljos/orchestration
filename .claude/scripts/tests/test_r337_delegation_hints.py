"""R337 위임 권고 과잉 제거 — 프롬프트 훅이 흔한 글자(«다»·«전체»·«모든») 만 보고 Explore 병렬 위임을 «즉시 실행» 으로 권하던 것.

실측(2026-11-20): 실제 요청 120건 중 suggest_skills 'Explore agent 병렬 dispatch' 권고 75건(63%) · auto-explore 14건 ·
classify-task Codex 권고 0건. 판단 정본은 execution-contract.md § 7 하나 — 훅은 «검토» 힌트만 준다."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PROMPT = ROOT / ".claude" / "hooks" / "prompt"


def _load(name, path):
    sys.path.insert(0, str(PROMPT))
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ORDINARY = ["R334 처리했습니다 다음 진행해", "전체 작업을 모두 끝내고 보고해", "버그 다 고쳐줘", "전부 커밋하고 push 해",
            "모든 요청 처리해"]
SURVEY = ["kit 전수조사 해줘", "모든 파일 100% read 로 확인", "전수 조사로 훅 목록 정리"]


def _explore_hint(m, text):
    common = _load("_common_r337", PROMPT / "_common.py")
    return [txt for rx, _ic, txt in m.TABLE if "위임" in txt and common.search(rx, text.lower())]


def test_suggest_skills_no_delegation_hint_on_ordinary_sentences():
    m = _load("suggest_skills_r337", PROMPT / "suggest_skills.py")
    assert all(not _explore_hint(m, t) for t in ORDINARY), [t for t in ORDINARY if _explore_hint(m, t)]
    assert all(_explore_hint(m, t) for t in SURVEY), [t for t in SURVEY if not _explore_hint(m, t)]
    assert "즉시 반영-실행" not in m.TAIL.split("종전")[0] and "자동 실행 아님" in m.HEAD
    assert not any("병렬 dispatch" in txt for _rx, _ic, txt in m.TABLE)


def test_auto_explore_triggers_only_explicit_survey_and_no_speed_claim():
    m = _load("auto_explore_r337", ROOT / ".claude" / "scripts" / "auto-explore-on-task.py")
    assert not any(m.detect_explore_trigger(t) for t in ORDINARY)
    assert all(m.detect_explore_trigger(t) for t in SURVEY)
    msg = m.generate_system_message_injection()
    assert "3-5x" not in msg and "자동 위임 아님" in msg and "§ 7" in msg


def test_policy_docs_have_no_fixed_number_delegation_triggers():
    sub = (ROOT / ".claude" / "rules" / "subagent-delegation.md").read_text(encoding="utf-8")
    ec = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / ".claude" / "rules").glob("execution-contract*.md"))   # R1149 항목 4: 공통 핵심 + -kit 전문
    for bad in ("= 3배 속도", "general-purpose ×4 병렬", "codex-auto 대체 1순위", "→ Explore 병렬"):
        assert bad not in sub, bad
    assert "**3+ 파일** 동시 수정 필요" not in ec and "**300줄+ 예상** 구현" not in ec
    assert "고려 신호" in ec and "사용자가 \"Codex\" 를 명시하면 위임" in ec

def test_routing_skills_single_frontmatter_and_no_auto_codex_by_size():
    """57차 결함 4: 스킬(route_dispatch·auto-planner)은 이 시험 밖이라 frontmatter 2중·이름만 있는 description·
    «800k 이상 → codex-auto» 자동 위임이 남았다. 스킬은 머리말 1개 · description = 용도 · 크기만으로 Codex 위임 X."""
    import re
    bad = []
    for name in ("route_dispatch", "auto-planner"):
        for base in ("plugins/exec_orch/skills", ".claude/skills"):
            s = (ROOT / base / (name + ".md")).read_text(encoding="utf-8")
            head = s.split("\n---", 1)[0]
            desc = re.search(r"^description:\s*\|?\s*\n?\s*(.+)$", head, re.M)
            if (not s.startswith("---") or s.count("\nname:") != 1 or not desc or desc.group(1).strip() == name
                    or re.search(r"token_estimate\s*>=\s*800k[^\n]*\n\s*IF quota\.codex_ok", s)):
                bad.append(base + "/" + name)
    assert bad == []

def test_all_skills_single_frontmatter_with_purpose_description():
    """57차 결함 4 같은 종류: plugins 스킬 51개가 «이름만 있는 description 머리말 + '--' 로 시작하는 깨진 둘째 머리말» 꼴이라
    실제 적용되는 description 이 이름뿐이었다 (용도 설명이 둘째 블록에 묻힘)."""
    import re
    bad = []
    for f in sorted(ROOT.glob("plugins/*/skills/*.md")):
        s = f.read_text(encoding="utf-8").replace("\r\n", "\n")
        if not s.startswith("---\n"):
            continue
        head, _, body = s[4:].partition("\n---\n")
        name = re.search(r"^name:\s*(.+)$", head, re.M)
        desc = re.search(r"^description:\s*\|?\s*\n?\s*(.+)$", head, re.M)
        # 60차 D8: «---» 로 시작하는 둘째 머리말과 «이름 skill» 자리표시도 잡는다 (종전엔 «--» 꼴·이름과 같은 설명만 봄)
        if (body.lstrip("\n").startswith(("--\nname:", "---\nname:")) or
                (name and desc and desc.group(1).strip().strip('"') in (name.group(1).strip(), name.group(1).strip() + " skill"))):
            bad.append(str(f.relative_to(ROOT)))
    assert bad == []

def test_59_d12_line_count_is_not_codex_but_explicit_is():
    """59차 D12: «로그인 화면 500줄 구현해줘» 를 ai=codex 로 분류해 매 프롬프트 «codex 위임 권장 · 자동 dispatch» 를 주입했다."""
    m = _load("classify_task_59", ROOT / ".claude" / "scripts" / "classify-task.py")
    got = [m.classify(x).get("ai") for x in ("로그인 화면 500줄 구현해줘", "5개 파일 리팩토링해줘", "codex로 리뷰해줘",
                                          "codex 로 3개 파일 수정")]
    assert got == ["claude", "claude", "codex", "codex"]


def test_59_d12_efficiency_hint_no_auto_codex_for_line_count():
    src = (ROOT / ".claude" / "hooks" / "prompt" / "detect_efficiency.py").read_text(encoding="utf-8")
    assert "대용량 코드 자동 위임" not in src and "Codex ×4 병렬" not in src

def test_59_d12_docs_have_no_line_count_codex_threshold():
    """59차 D12 문서판: AGENTS·README·guide·context/rules·exec_orch rules·team-lead 에이전트 4사본·skill-02·05-execute·
    rules-ref best-practices(+ IDE 내보내기 사본) 에 «500줄+ → Codex» 고정 숫자 위임이 남았다 (R337)."""
    import re
    paths = ["AGENTS.md", "README.md", "guide.txt", "context/rules.md", "plugins/exec_orch/rules.md",
             ".claude/agents/agent-01-team-lead.md", "plugins/exec_orch/agents/agent-01-team-lead.md",
             "plugins/exec_learning/agents/agent-01-team-lead.md", "plugins/mcp_collab/agents/agent-01-team-lead.md",
             ".claude/skills/skill-02-implement.md", ".claude/workflows/05-execute.yaml", ".claude/rules-ref/best-practices.md",
             ".cursorrules", ".windsurfrules", ".github/copilot-instructions.md", ".cursor/rules/kit-rules.mdc"]
    rx = re.compile(r"(500|300)\s*(줄|lines?)\s*(\+|이상)?[^\n]{0,40}(Codex|codex|위임|delegation)|"
                    r"(Codex|codex|위임|delegation)[^\n]{0,40}(500|300)\s*(줄|lines?)|(over|under|>=|<)\s*500[- ]lines?|500-line threshold")
    bad = [p + ":" + str(i + 1) for p in paths if (ROOT / p).exists()
           for i, line in enumerate((ROOT / p).read_text(encoding="utf-8").splitlines())
           if rx.search(line) and not re.search(r"않|기준 X|threshold\)|no line-count|not automatic", line)]
    assert bad == []


def test_60_d6_codex_word_followed_by_other_noun_is_not_explicit():
    m = _load("classify_task_60", ROOT / ".claude" / "scripts" / "classify-task.py")
    got = [m.classify(x).get("ai") for x in ("codex 로그 확인해줘", "codex 보고서 요약해줘", "codex로서 검토", "codex로 구현")]
    assert got == ["claude", "claude", "codex", "codex"]


def test_61_d6_explicit_codex_with_endings_kept():
    """61차 D6: 뒤 한글 경계 때문에 «codex시켜서»·«codex로도»·«codex에게도» 를 명시로 못 봤다 (HEAD 는 봄) · «codex 실행 로그» 는 명시 아님."""
    m = _load("classify_task_61", ROOT / ".claude" / "scripts" / "classify-task.py")
    got = [m.classify(x).get("ai") for x in ("codex시켜서 구현", "codex로도 확인", "codex에게도 맡겨", "codex 실행 로그 확인해줘",
                                              "codex 리뷰 결과 보고서 요약")]
    assert got == ["codex", "codex", "codex", "claude", "claude"]



def test_codex_worker_count_docs_match_config_cap():
    """결함 점검: 소개 그림·스킬·규칙이 «Codex ×4 병렬» 로 적어 워커 상한(orca-workers-config)과 어긋났다.
    63차: 고친 9개 파일만·«×» 표기만 봐서 route_dispatch·guide·test-gen 등 18곳(«병렬 4개»·"codex": 4·«4개 워커»)을 놓침 →
    저장소 문서·스크립트 전체 · 표기 5가지 · codex/claude/gemini 상한 각각. 명령줄 인자 예시(codex-auto 10 = 사용자가 준 수 우선)와
    날짜 박힌 이력 문서는 제외. WC_ROOT 로 옛 판 역검증."""
    import json, os, re, subprocess
    root = Path(os.environ.get("WC_ROOT") or ROOT)
    cap = json.loads((ROOT / ".claude" / "orca-workers-config.json").read_text(encoding="utf-8"))["workers"]
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "plugins", ".claude/rules", ".claude/rules-ref", ".claude/skills",
                            ".claude/commands", ".claude/agents", ".claude/scripts", ".claude/hooks", "setup/templates", "guide.txt",
                            "CLAUDE.md", "docs/ssj", "docs/build_claude_process_100.py", "README.md",
                            "install.bat", "setup/modules", ".claude-plugin", "context"],   # 64차: 설치 안내·매니페스트도 · 65차: context
                           capture_output=True, text=True, encoding="utf-8").stdout.split()
    rx = re.compile(r"(?i)(codex|claude|gemini)(?:(?!haiku|llama|gemini|claude|codex)[^\n|×]){0,30}?(?:×\s*(\d+)\b|\(\s*(?:병렬|기본)\s*(\d+)\s*[개대]|\b(\d+)\s*개\s*(?:병렬|워커))"
                    r"|\"(codex|claude|gemini)\"\s*:\s*(\d+)\s*,")
    bad = []
    for f in files:
        if (not f.endswith((".md", ".py", ".sh", ".txt", ".bat", ".yaml", ".json")) or "/tests/" in f or "skill-ppt-pitfalls" in f
                or not (root / f).is_file()):
            continue
        for ln, line in enumerate((root / f).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            # 65차: «gemini-auto 2개» 는 인자 예시가 아니라 수 설명 → «N개» 꼴은 건너뛰지 않음 · 영어 «(18 workers)»·«10 parallel» 도 검사
            for m in re.finditer(r"(?i)\b(codex|claude|gemini)-auto\b(?:\s+(\d+)\s*개|[^\n]{0,60}?\b(\d+)\s*(?:parallel|workers?)\b)", line):
                n = int(m.group(2) or m.group(3))
                if (m.group(1).lower() in cap and n > cap[m.group(1).lower()] and n < 100
                        and not re.search(r"-auto\s+(?:--parallel\s+)?" + str(n) + r"\b(?!\s*개)", line)):
                    bad.append(f"{f}:{ln}: {m.group(0)[:50]}")
            if re.search(r"\b(?:codex|claude|gemini|haiku)-auto\s+\d+(?!\s*개)", line):
                continue
            for m in rx.finditer(line):
                who = (m.group(1) or m.group(5)).lower()
                n = int(next(g for g in (m.group(2), m.group(3), m.group(4), m.group(6)) if g))
                if who in cap and n > cap[who] and n < 100:
                    bad.append(f"{f}:{ln}: {m.group(0)[:50]}")
    assert bad == []

def test_legacy_numbered_skills_have_frontmatter():
    """결함 점검 D9: 원본(plugins/)이 없는 옛 번호형 스킬 16개(skill-01·13·39 …)가 머리말 없이 .claude/skills 에만 있어
    위 시험(plugins 만 · 머리말 없으면 건너뜀)에 안 걸렸다 → 이름·용도 설명이 등록되지 않음. SKILLS_DIR 로 옛 판 역검증."""
    import os, re
    d = Path(os.environ.get("SKILLS_DIR") or ROOT / ".claude" / "skills")
    bad = []
    for f in sorted(d.glob("skill-[0-9][0-9]-*.md")):
        s = f.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        head = s[4:].partition("\n---\n")[0] if s.startswith("---\n") else ""
        name = re.search(r"^name:\s*(.+)$", head, re.M)
        desc = re.search(r'^description:\s*"?(.+?)"?\s*$', head, re.M)
        if not (name and name.group(1).strip() == f.stem and desc and desc.group(1).strip() not in ("", f.stem)):
            bad.append(f.name)
    assert bad == []


def _ct62():
    import os
    return _load("classify_task_62", Path(os.environ.get("CT_SRC") or ROOT / ".claude" / "scripts" / "classify-task.py"))


@pytest.mark.parametrize("text", ["codex 실행 이력 보여줘", "codex 호출 횟수 알려줘", "codex 리뷰 내용 요약해줘",
                                  "codex에게서 받은 보고서 요약", "codex 보고 내용 정리해"])
def test_62_d6_codex_mention_is_not_explicit(text):
    """62차 D6: «codex 보고 내용»(60차보다 나빠짐)·이력·횟수·내용·«에게서» 를 사용자 명시 위임으로 봤다. CT_SRC 로 옛 판 역검증."""
    assert _ct62().classify(text).get("ai") != "codex"


@pytest.mark.parametrize("text", ["codex를 시켜서 구현해", "Codex 로도 확인", "CODEX로 구현", "codex 보고 구현하라고 해"])
def test_62_d6_explicit_codex_variants(text):
    assert _ct62().classify(text).get("ai") == "codex"


@pytest.mark.parametrize("text", ["codex 실행 내역 보여줘", "codex 호출 수 알려줘", "codex 실행했던 기록 보여줘", "codex 호출 건수 통계",
                                  # 67차 D4: 목록 방식 4번째 재발 → 시키는 말일 때만 명시
                                  "codex 실행 시간 알려줘", "codex 호출 비용 얼마야", "codex 실행한 적 있어?", "codex 실행 중이야?",
                                  "codex 실행 여부 확인", "codex 실행된 거 있어?",
                                  # 69차 R5: 이력·질문
                                  "codex 실행 해봤어?", "codex 실행해서 나온 로그 보여줘", "codex 실행하고 나서 어떻게 됐어?",
                                  "codex 호출 좀 줄여", "codex 리뷰 받아본 적 있어?", "codex 실행, 시간 얼마?", "codex 검증하고 있는 거야?",
                                  # 71차 D1: 시키는 말 꼴이 섞인 질문·이력
                                  "codex 실행해도 돼?", "codex 실행해야 하나?", "codex 실행해본 결과", "codex 실행해서 생긴 파일",
                                  "codex 검증해서 뭐 나왔어?", "codex 리뷰 해본 적 있어?", "codex 구현해 둔 거 어디?",
                                  # 73차 D2b: ~ㄴ가·~는가·괜찮아 질문
                                  "codex 실행 가능한가", "codex 실행 되는가", "codex 실행 괜찮아", "codex 실행해 봤어",
                                  # 75차 #1·#2: 그만두기·물음표 없는 질문·상태 진술 · 이어 주는 말 뒤 이력
                                  "codex 실행 중지해", "codex 실행 취소해줘", "codex 호출 끄기", "codex 실행할까요",
                                  "codex 실행 느려요", "codex 호출 비싸요", "codex 실행 가능해", "codex 실행 후 나온 로그",
                                  # 76차 D1·D2: 상태 진술·그만두기 · «codex로/써/에게» 꼴의 질문·금지·상태
                                  "codex 실행 안돼요", "codex 실행 못해요", "codex 실행 돼요", "codex 리뷰 좋아요", "codex 검증 정확해",
                                  "codex 호출 많아", "codex 호출 비활성화해", "codex 실행 종료해줘", "codex 호출 차단해", "codex 실행 막아줘",
                                  "codex로 하면 느려요", "codex로 할까요", "codex로 하지 마", "codex 써도 돼?", "codex에게 맡기지 마",
                                  # 79차 R2-a·b: 금지·그만두기 바람 · 인용된 바람
                                  "codex 실행 안 했으면 좋겠어", "codex로 안 했으면 좋겠어", "codex 호출 안 하면 좋겠어",
                                  "codex 실행 그만했으면 좋겠어", "codex 실행 중지했으면 좋겠어", "codex로 그만 했으면 좋겠어",
                                  "codex 실행했으면 좋겠다고 했잖아", "codex로 했으면 좋겠다고 말했었지",
                                  "codex로 돌렸는데 로그 보여줘", "codex로 실행했으니 이제 정리해",   # 79차 R2-c
                                  # 80차 R6-b·c: 인용 바람 5꼴 · 바람 뒤 이음말로 뒤집힘
                                  "codex 실행했으면 좋겠대", "codex 실행했으면 좋겠다며", "codex 실행했으면 좋겠다던데", "codex 실행했으면 좋겠다더라", "codex 실행했으면 좋겠다네", "codex 실행했으면 좋겠댔어", "codex 실행했으면 좋겠다면서", "codex 실행했으면 좋겠답니다", "codex 실행했으면 좋겠다 그러더라", "codex 실행했으면 좋겠다 그러던데", "codex 실행했으면 좋겠다 그러길래",   # 83차 #12
                                  "codex 실행했으면 좋겠다는 의견", "codex 실행했으면 좋겠다 했잖아",
                                  "codex 실행 했으면 좋겠지만 안 돼"])
def test_65_codex_history_question_is_not_explicit(text):
    """65차 6b: «실행 내역»·«호출 수»·«실행했던 기록» 을 사용자 명시 위임으로 봐 위임 힌트가 잘못 주입됐다. CT_SRC 로 옛 판 역검증."""
    assert _ct62().classify(text).get("ai") != "codex"


@pytest.mark.parametrize("text", ["codex 실행해", "codex 호출해서 검증", "codex 구현 맡겨", "codex 검증해줘", "codex 리뷰 받아", "codex 실행",
                                  # 69차 R5: 67차가 좁혀 놓친 진짜 명시 (HEAD 는 잡음)
                                  "codex 리뷰 요청합니다", "codex 실행 바람", "codex 실행할 것", "codex 호출하여 검증",
                                  "codex 검증을 해줘", "codex 리뷰를 받아", "codex 검증 돌려", "codex 구현 진행해", "이건 codex 구현으로 가자",
                                  # 71차 D1: 목록 밖 명시 (HEAD 는 잡음 · 69차 판은 놓침)
                                  "codex 실행 시작해", "codex 리뷰 한번 받아보자", "codex 구현 가자", "codex 실행 ㄱ", "codex 검증 하자",
                                  "codex 리뷰 받자", "codex 구현 맡김", "codex 실행 요망", "codex 검증 고고", "codex 구현하자",
                                  "codex 실행 바랍니다", "codex 검증 필요",
                                  # 73차 D1: 시키는 말 뒤 다른 구절이 위임을 지우던 회귀 · D2: 봐·함·착수·개시·수행·ok
                                  "codex 실행해, 결과는 나중에", "codex 실행해 줘 (있는 파일만)", "codex 구현 해줘 — 로그도 남겨",
                                  "codex 검증 해 주고 결과 보고해", "codex 실행해줘 없으면 gemini", "codex 실행 해주세요 시간 없어",
                                  "codex 실행 해서 결과 보여줘", "codex 실행 해봐", "codex 리뷰 받아봐", "codex 실행 시켜봐",
                                  "codex 실행 해야 함", "codex 구현 착수", "codex 실행 개시", "codex 실행 수행", "codex 실행 ok", "codex 구현 부탁",
                                  "codex 실행 후 결과 보여줘", "codex 리뷰 하고 정리해줘",   # 75차 #2b
                                  "codex를 실행해줘", "codex 를 호출해줘", "codex로 리뷰 받아", "codex에게 맡겨",   # 76차 D2
                                  "codex 실행했으면 좋겠어", "codex로 실행했었는데 다시 해줘", "codex로 해줘",   # 78차 D-C1
                                  "codex 리뷰 받았으면 좋겠어", "codex 구현 맡겼으면 좋겠어", "codex 검증 시켰으면 좋겠어",
                                  "codex 실행했으면 좋겠다 네가 하지 말고", "codex로 돌렸으면 좋겠다 더는 못 기다려",
                                  "codex 실행했으면 좋겠다 그러면 바로 해줘", "codex로 돌렸으면 좋겠다 그러고 결과 보여줘",   # 84차 D5 (이음말 그러면·그러고)   # 83차 #11 (띄어 쓴 다음 낱말은 인용 아님)   # 80차 R6-a
                                  "codex 실행했으면 좋겠다"])
def test_65_codex_explicit_still_explicit(text):
    assert _ct62().classify(text).get("ai") == "codex"
