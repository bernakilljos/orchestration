"""R274·R275 (2026-11-16): 원장 미등록 분류 · 영향 의존 · 공통화 4항목 · 추측수정 · 디자인 검증(Golden Baseline·
Visual Quality Gate·Design Ownership Lock·Anti-Ping-Pong 연결). 위반 주입 → 탐지 · 정상 → 오탐 없음 · 기록 없음 → 미측정."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


SL = _load("sl_r275", Path(os.environ.get("SL_SRC") or KIT / ".claude/scripts/statusline_context.py"))   # SL_SRC = 옛 판 역검증


def test_r274_do_first_messages_register_as_execute():
    m = _load("lar_r274", KIT / ".claude/hooks/prompt/ledger_auto_register.py")
    cases = {"이거 다하고 한번에 보고하라고 몇번이나 말해": "execute", "이어서할일 다 끝내고... 이것까지 해서 다시 보고해": "execute",
             "이것까지 하고 fifo로 해서 다 되면 다시 보고해": "execute", "다시 보고해줘 짤려서": "report_request",
             "다시보고해줘": "report_request", "지금 상태 어때": "status", "몇 건 남았어": "status", "왜 이래": "status"}
    for text, want in cases.items():
        assert m._classify(text) == want, text


def test_r275_impact_counts_real_references(tmp_path):
    s = tmp_path / ".claude" / "scripts"
    s.mkdir(parents=True)
    (s / "core_mod.py").write_text("X = 1\n", encoding="utf-8")
    (s / "user_a.py").write_text("import core_mod\n", encoding="utf-8")
    (s / "user_b.sh").write_text("python core_mod.py\n", encoding="utf-8")
    (s / "other.py").write_text("print('core_modx')\n", encoding="utf-8")   # 다른 이름 (경계) → 제외
    (tmp_path / ".claude" / "state").mkdir()
    assert SL._impact_compute(str(tmp_path), [".claude/scripts/core_mod.py"]) == 2
    assert SL._impact_dependents(str(tmp_path), [".claude/scripts/core_mod.py"]) == "의존 2"   # 캐시 경로
    assert SL._impact_dependents(str(tmp_path), ["docs/a.md"]) == "의존 해당없음"


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_impact_cache_miss_returns_fast_and_spawns_once(tmp_path, monkeypatch):
    """2026-11-18: 캐시가 없으면 렌더 안에서 세지 않고 백그라운드 1개만 띄우고 «⏳» (종전: 렌더마다 1.5초 · 상태줄 1.8~2.0초)."""
    s = tmp_path / ".claude" / "scripts"
    s.mkdir(parents=True)
    (s / "core_mod.py").write_text("X = 1\n", encoding="utf-8")
    (tmp_path / ".claude" / "state").mkdir()
    calls, counted = [], []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(SL, "_impact_compute", lambda *a, **k: counted.append(a))
    t0 = time.time()
    r1 = SL._impact_dependents(str(tmp_path), [".claude/scripts/core_mod.py"])
    r2 = SL._impact_dependents(str(tmp_path), [".claude/scripts/core_mod.py"])   # 잠금 중 → 다시 안 띄움
    assert "⏳" in r1 and "⏳" in r2 and "의존" not in r1
    assert len(calls) == 1 and "--impact-worker" in calls[0][0]
    assert not counted                      # 렌더 안에서 세지 않음 = 이 시험의 계약 (시간은 보조)
    assert time.time() - t0 < 1.5           # 01-01 CI Linux 0.556초(커버리지 측정 중) — 고치기 전에는 렌더 1회가 1.5초, 2회면 3초


def test_r275_reuse_metrics_detect_reuse_bypass_dup_new(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    comp = tmp_path / "src" / "components"
    comp.mkdir(parents=True)
    (comp / "Button.vue").write_text("<template/>", encoding="utf-8")
    pages = tmp_path / "src" / "pages"
    pages.mkdir()
    (pages / "Button.vue").write_text("<style>.a{color:red;margin:0 auto}</style>", encoding="utf-8")   # 공통과 같은 이름 = 우회
    (pages / "Home.vue").write_text("import B from '../components/Button.vue'\n<style>.b{margin:0 auto;color:red}</style>",
                                    encoding="utf-8")                                                  # 재사용 + 같은 선언 = 중복
    (comp / "Card.vue").write_text("<template/>", encoding="utf-8")
    monkeypatch.setattr(SL, "_git_new_files", lambda cwd: {"src/components/Card.vue"})
    files = ["src/pages/Button.vue", "src/pages/Home.vue", "src/components/Card.vue"]
    out = SL._reuse_metrics(str(tmp_path), files)
    assert "재사용 1" in out and "우회 1" in out and "CSS중복 1" in out and "신규공통 1" in out, out
    assert "UI 변경 없음" in SL._reuse_metrics(str(tmp_path), ["a.py"])
    assert "⏳" in SL._reuse_metrics(str(tmp_path), None)                     # git 실패 = 미측정 (0 아님)


def test_r275_guess_edits_counts_edits_without_prior_look():
    now = time.time()
    ev = lambda ts, step, inp: json.dumps({"kind": "tool", "ts": ts, "step": step, "detail": json.dumps({"input": inp})})
    lines = [ev(now - 100, "Read", "C:\\p\\a.py"), ev(now - 90, "Edit", "C:\\p\\a.py"),       # 읽고 수정 → 정상
             ev(now - 80, "Edit", "C:\\p\\b.py"),                                             # 안 보고 수정 → 추측
             ev(now - 70, "Bash", "grep -n x c.py"), ev(now - 60, "Edit", "C:\\p\\c.py"),     # 검색 후 수정 → 정상
             ev(now - 9000, "Read", "C:\\p\\d.py"), ev(now - 50, "Edit", "C:\\p\\d.py")]     # 2시간 넘은 읽기 → 추측
    assert SL._guess_edits(lines, now - 86400) == 2
    assert SL._guess_edits([], now - 86400) is None                                          # 기록 없음 = 미측정


def test_r275_control_line_shows_unauthorized_and_guess(tmp_path):
    logs = tmp_path / ".claude" / "logs"
    logs.mkdir(parents=True)
    t = time.strftime("%Y-%m-%d %H:%M:%S")
    (logs / "design-gate.log").write_text(f"[{t}] UNAUTHORIZED statusline · 1줄 왼쪽 라벨\n[{t}] PASS statusline · ok\n",
                                          encoding="utf-8")
    now = time.time()
    (logs / "trace-events.jsonl").write_text(json.dumps({"kind": "tool", "ts": now, "step": "Edit",
                                                         "detail": json.dumps({"input": "x.py"})}) + "\n", encoding="utf-8")
    line = SL._control_line(str(tmp_path))
    assert "임의변경 1" in line and "추측수정 1" in line
    empty = tmp_path / "e"
    (empty / ".claude").mkdir(parents=True)
    line2 = SL._control_line(str(empty))
    assert "임의변경 미측정" in line2 and "추측수정 미측정" in line2


@pytest.fixture()
def dg(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    m = _load("dg_r275", KIT / ".claude/scripts/design-gate.py")
    monkeypatch.setattr(m, "_ping_pong", lambda: "ok")
    return m


SAMPLE = ("  🧠️ 토큰    │ 50%\n  🎨️ 디자인  │ 기한 0 ▶   💻️ 개발    │ R1\n  🛑️ 통제    │ 승인차단 1 ▶   ✅️ 검증    │ test 1\n"
          "  🔐️ 증명    │ git 1\n  📡️ 인프라  │ MCP 8/8\n  🤖️ 서브    │ 없음\n")   # 5줄 미만 = 미측정 규칙 → 6줄


def test_r275_design_gate_lock_baseline_and_quality(dg):
    dg.BASE.mkdir(parents=True)
    (dg.BASE / "statusline.json").write_text(json.dumps({"columns": 250, **dg.signature(SAMPLE)}), encoding="utf-8")
    assert dg.cmd_check_statusline(SAMPLE.replace("50%", "99%")) == 0            # 값만 바뀜 → 구조 같음 PASS
    moved = SAMPLE.replace("  🛑️ 통제    │", "  🛑️ 통제   │")                    # │ 한 칸 이동 = 승인 구조 변경
    assert dg.cmd_check_statusline(moved) == 2                                    # 해제 없음 → UNAUTHORIZED (임의변경)
    assert dg.violations() == 1
    dg.cmd_unlock("statusline", "사용자 지시로 라벨 조정")
    assert dg.cmd_check_statusline(moved) == 1                                    # 해제 상태 → FAIL (임의변경 아님)
    assert dg.violations() == 1
    assert dg.cmd_check_statusline(SAMPLE + "  🔒️ 이력    │ x\n") == 1            # 줄 수 변경도 탐지


def test_r275_visual_quality_gate_image(dg, tmp_path):
    from PIL import Image
    a, b, c = tmp_path / "a.png", tmp_path / "b.png", tmp_path / "c.png"
    Image.new("RGB", (100, 100), "white").save(a)
    Image.new("RGB", (100, 100), "white").save(b)
    im = Image.new("RGB", (100, 100), "white")
    for x in range(30):
        for y in range(30):
            im.putpixel((x, y), (0, 0, 0))
    im.save(c)
    assert dg.cmd_image("home", str(b)) == 3                                      # 기준 없음 = 미측정
    dg.cmd_image_baseline("home", str(a))
    assert dg.cmd_image("home", str(b)) == 0                                      # 같은 화면 PASS
    assert dg.cmd_image("home", str(c)) == 2                                      # 9% 바뀜 → 해제 없이 = UNAUTHORIZED


# R275 후속 (2026-11-20 · 사용자 조건부 승인): 운영 데이터(요청 원장·대화 이력 등)가 없는 CI 에서는 디자인·개발·품질추세·요청·이력
#   게이지가 비어 상태줄이 7줄로 나와 실제 렌더 비교가 늘 실패했다 (새 clone 재현: '줄 수 10 → 7').
#   → ① 계약 시험(항상 실행): extra_gauges 만 결정적 fixture 로 바꾸고 실제 상태줄 코드로 렌더 → 기준선과 구조 비교 + 역검증
#     ② 운영 통합 시험: 운영 데이터가 있을 때만 판정 · 없으면 NOT_VERIFIED 사유로 넘김 (CI 는 -rs 로 사유 표시 · PASS 로 세지 않음)
_GAUGE_FIXTURE = {k: f"fixture-{k}" for k in ("design", "dev", "impact", "reuse", "trend", "ledger", "control", "verify",
                                                "proof", "ready", "infra", "errors", "history", "drift", "health")}
_GAUGE_FIXTURE.update({"agents": "실행 중 없음", "cost": "", "fast": "", "session": "", "week": "", "line2": "", "line3": ""})


def _render_with_gauges(monkeypatch, capsys, gauges, columns):
    m = _load("sl_contract", KIT / ".claude/scripts/statusline_context.py")
    monkeypatch.setattr(m, "extra_gauges", lambda *a, **k: dict(gauges))
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("STATUSLINE_NO_BAND", "1")   # R421: 동결 11줄 배치 계약 (띠 mod 유무와 무관한 동결 기준)
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("{}"))
    capsys.readouterr()
    m.main()
    return capsys.readouterr().out


def test_r275_statusline_layout_contract_with_fixture(monkeypatch, capsys):
    """운영 데이터 없이도 항상 실행 — 실제 상태줄 조립·라벨·│ 위치가 승인 기준과 같은지 (값만 fixture)."""
    # 2026-12-04: 승인 기준(design-baseline)은 kit 에만 있다(전파 안 함 · merge-to-target 은 kit 커밋에서 직접 읽음) → 대상 격리 검증에선 건너뜀
    if not (KIT / ".claude" / "design-baseline" / "statusline.json").exists():
        pytest.skip("승인 기준 없음 (kit 전용 · 대상에는 전파하지 않음)")
    m = _load("dg_contract", KIT / ".claude/scripts/design-gate.py")
    base = json.loads((KIT / ".claude/design-baseline/statusline.json").read_text(encoding="utf-8"))
    out = _render_with_gauges(monkeypatch, capsys, _GAUGE_FIXTURE, base.get("columns", 250))
    assert not m.compare(base, m.signature(out)), m.compare(base, m.signature(out))
    # 2026-11-30 계약 변경 (사용자 «공통도 우리 11줄과 동일하게»): 게이지가 비어도 줄을 빼지 않고 «미측정» 으로 같은 구조 유지
    empty = dict(_GAUGE_FIXTURE, design="", dev="", history="", cost="")
    e_out = _render_with_gauges(monkeypatch, capsys, empty, base.get("columns", 250))
    assert not m.compare(base, m.signature(e_out)), m.compare(base, m.signature(e_out))
    assert "미측정 · 이 폴더 기록 없음" in e_out
    # 역검증: 실제로 줄이 빠지면(구조 변경) 탐지돼야 한다 (통과만 보는 시험 X)
    lines = out.splitlines()
    dropped = "\n".join(ln for ln in lines if "이력" not in ln)
    assert m.compare(base, m.signature(dropped))


def _has_operational_data() -> str:
    """운영 통합 판정 가능 여부 — 실사용에서만 생기는 요청 원장이 있어야 한다 (시험은 임시 폴더를 쓴다). 없으면 사유."""
    if not (KIT / ".claude" / "state" / "request-ledger.json").exists():
        return "요청 원장(.claude/state/request-ledger.json) 없음 — 새 clone·CI"
    return ""


def test_r275_real_statusline_matches_committed_baseline():
    """Design Ownership Lock 실제 적용 — 지금 상태줄 구조가 승인 기준(.claude/design-baseline/statusline.json)과 같아야 한다."""
    if not (KIT / ".claude" / "design-baseline" / "statusline.json").exists():
        pytest.skip("승인 기준 없음 (이 프로젝트는 상태줄 기준 미등록)")
    why = _has_operational_data()
    if why:
        pytest.skip(f"NOT_VERIFIED 운영 통합: {why} · 구조 계약은 test_r275_statusline_layout_contract_with_fixture 가 검증")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(KIT), PYTHONIOENCODING="utf-8", STATUSLINE_NO_BAND="1")
    m = _load("dg_real", KIT / ".claude/scripts/design-gate.py")
    base = json.loads((KIT / ".claude/design-baseline/statusline.json").read_text(encoding="utf-8"))
    out = subprocess.run([sys.executable, "-X", "utf8", str(KIT / ".claude/scripts/statusline_context.py")], input=b"{}",
                         capture_output=True, env=dict(env, COLUMNS=str(base.get("columns", 250))), timeout=120, cwd=str(KIT))
    diffs = m.compare(base, m.signature(out.stdout.decode("utf-8", "replace")))
    assert not diffs, diffs


def test_r275_review_fixes_design_gate(dg):
    """독립 리뷰 반영: 렌더 실패 = 미측정 · 같은 위반 반복 검사 = 1건 · 기준 덮어쓰기는 해제 후에만."""
    dg.BASE.mkdir(parents=True)
    (dg.BASE / "statusline.json").write_text(json.dumps({"columns": 250, **dg.signature(SAMPLE)}), encoding="utf-8")
    assert dg.cmd_check_statusline("") == 3                                       # 빈 출력 → 미측정 (위반 기록 X)
    moved = SAMPLE.replace("  🛑️ 통제    │", "  🛑️ 통제   │")
    assert dg.cmd_check_statusline(moved) == 2 and dg.cmd_check_statusline(moved) == 2
    assert dg.violations() == 1                                                   # 두 번 검사해도 같은 위반 1건
    assert dg.cmd_baseline_statusline() == 2                                      # 해제 없이 기준 덮어쓰기 거부


def test_r275_review_fixes_classifier_and_guess(tmp_path):
    m = _load("lar_r275b", KIT / ".claude/hooks/prompt/ledger_auto_register.py")
    assert m._classify("다 하고 나면 어떻게 돼?") != "execute"
    assert m._classify("그거 하라고 했던 이유가 뭐야") != "execute"
    P = "git " + "push"
    for t in (P + " -uf origin main 해줘", P + " -d origin old 해줘", P + " --tags 해줘", P + " --prune origin 해줘"):
        assert m._needs_approval(t), t
    for t in ("push 했고 --all 확인해줘", "push 후 :) 끝", P + " -u origin feature 해줘"):
        assert not m._needs_approval(t), t
    now = time.time()
    ev = lambda ts, step, inp: json.dumps({"kind": "tool", "ts": ts, "step": step, "detail": json.dumps({"input": inp})})
    lines = [ev(now - 10, "Write", str(tmp_path / "new.py")),                     # 새 파일 생성 → 추측 아님
             ev(now - 9, "Bash", "grep x data.py"), ev(now - 8, "Edit", "C:/p/a.py")]   # data.py 검색 ≠ a.py 를 봄
    assert SL._guess_edits(lines, now - 86400) == 1


def test_r275_unchecked_design_shows_not_checked(tmp_path):
    logs = tmp_path / ".claude" / "logs"
    logs.mkdir(parents=True)
    (logs / "design-gate.log").write_text("[2026-11-16 10:00:00] BASELINE statusline · 10줄\n", encoding="utf-8")
    assert "임의변경 미검사" in SL._control_line(str(tmp_path))                     # 검사 기록 없음 = 0 아님


def _gauge_root(monkeypatch, capsys, tmp_path, src, project_dir):
    """main() 이 extra_gauges 에 넘기는 기록 폴더를 잡는다 (cwd = 설치본이 있는 다른 저장소)."""
    other = tmp_path / "other-repo"
    (other / ".claude" / "state").mkdir(parents=True)
    seen = {}
    m = _load("sl_root_%d" % len(str(project_dir)), src)
    monkeypatch.setattr(m, "extra_gauges", lambda c, d=None: (seen.setdefault("cwd", c), {})[1])
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(other)
    data = {"session_id": "t", "cwd": str(other), "workspace": {"current_dir": str(other), "project_dir": str(project_dir)}}
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(data)))
    m.main()
    capsys.readouterr()
    return os.path.normcase(os.path.abspath(seen["cwd"])), other


def test_statusline_reads_session_project_records_when_cwd_is_other_repo(monkeypatch, capsys, tmp_path):
    """2026-12-01 사용자 «미측정·이 폴더 기록 없음 이라고 하지 마»: 세션 중 다른 저장소(설치본 · 기록 0건)로 cd 해도
    기록 정본 = 세션 프로젝트(workspace.project_dir · 훅이 쓰는 곳) · 세션 프로젝트가 그 저장소 자체면 그대로."""
    proj = tmp_path / "session-proj"
    (proj / ".claude" / "state").mkdir(parents=True)
    got, _ = _gauge_root(monkeypatch, capsys, tmp_path, KIT / ".claude/scripts/statusline_context.py", proj)
    assert got == os.path.normcase(os.path.abspath(proj))
    # 세션 프로젝트 = 그 저장소 자체 → 그 저장소 기록 (정직한 미측정 유지 · 다른 곳 값을 빌려오지 않음)
    got2, other = _gauge_root(monkeypatch, capsys, tmp_path / "b", KIT / ".claude/scripts/statusline_context.py", tmp_path / "b" / "other-repo")
    assert got2 == os.path.normcase(os.path.abspath(other))



def test_r375_53_chdir_failure_keeps_single_root(monkeypatch, capsys, tmp_path):
    """R375 53차 P1: chdir 이 실패해도 cwd 변수만 세션 프로젝트로 바꾸면 상대 경로 게이지(실행 위치)와 절대 경로 게이지가
    서로 다른 저장소를 읽었다 → 실패하면 둘 다 원래 위치(정본 단일)."""
    proj = tmp_path / "session-proj"
    (proj / ".claude" / "state").mkdir(parents=True)
    other = tmp_path / "other-repo"
    (other / ".claude" / "state").mkdir(parents=True)
    seen = {}
    m = _load("sl_chdir_fail", KIT / ".claude/scripts/statusline_context.py")
    monkeypatch.setattr(m, "extra_gauges", lambda c, d=None: (seen.update(cwd=c, proc=os.getcwd()), {})[1])
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(other)
    real = os.chdir

    def deny(p):
        if os.path.normcase(os.path.abspath(str(p))) == os.path.normcase(os.path.abspath(proj)):
            raise PermissionError("접근 거부 주입")
        return real(p)
    monkeypatch.setattr(m.os, "chdir", deny)
    data = {"session_id": "t", "cwd": str(other), "workspace": {"current_dir": str(other), "project_dir": str(proj)}}
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(data)))
    m.main()
    capsys.readouterr()
    norm = lambda x: os.path.normcase(os.path.abspath(x))
    assert norm(seen["cwd"]) == norm(seen["proc"]) == norm(other)


def test_r426_fast_width_matches_wcwidth():
    """R426 속도: 내장 폭 계산이 wcwidth 와 같은 값 (한 글자 전수 + 결합 이모지 섞은 무작위 문자열) · 상태줄 모듈 로드는 wcwidth 를 안 불러옴."""
    wc = pytest.importorskip("wcwidth")
    import random
    import unicodedata as ud
    m = _load("sl_r426", KIT / ".claude/scripts/statusline_context.py")
    bad = [o for o in list(range(0x20, 0xD800)) + list(range(0xE000, 0x30000))
           if ud.category(chr(o)) != "Cn" and m._fast_wcwidth(chr(o)) != wc.wcwidth(chr(o))]
    assert bad == [], [hex(o) for o in bad[:10]]
    pool = [chr(o) for a, b in m._FAST_W_RANGES for o in range(a, b + 1, 7) if ud.category(chr(o)) != "Cn"]
    pool += ["‍", "️", "︎", "\U0001F3FB", "क", "ः", "\U0001F1F0", "👨‍👩‍👧", "⚠️", "₩"]
    rnd = random.Random(426)
    for _ in range(20000):
        s = "".join(rnd.choice(pool) for _ in range(rnd.randint(1, 12)))
        assert m._fast_wcswidth(s) == wc.wcswidth(s), repr(s)
    # 역검증: 구역 밖 글자(데바나가리 결합 부호)는 원래 계산으로 넘어가 같은 값
    assert m._fast_wcwidth("ः") == wc.wcwidth("ः")


def test_r425_heavy_ttl_cache(monkeypatch, tmp_path):
    """R425: 무거운 계산은 TTL 안에서 재사용 · None(미측정)은 저장 안 함 · TTL 0 = 매번 계산."""
    m = _load("sl_r425", KIT / ".claude/scripts/statusline_context.py")
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    calls = []
    fn = lambda: (calls.append(1), {"n": len(calls)})[1]   # noqa: E731
    monkeypatch.setenv("STATUSLINE_HEAVY_TTL", "30")
    assert m._ttl_value(str(tmp_path), "k", fn) == {"n": 1}
    assert m._ttl_value(str(tmp_path), "k", fn) == {"n": 1} and len(calls) == 1      # 재사용
    none_calls = []
    assert m._ttl_value(str(tmp_path), "u", lambda: none_calls.append(1)) is None
    assert m._ttl_value(str(tmp_path), "u", lambda: none_calls.append(1)) is None and len(none_calls) == 2   # 미측정은 굳지 않음
    monkeypatch.setenv("STATUSLINE_HEAVY_TTL", "0")
    m._ttl_value(str(tmp_path), "k", fn)
    assert len(calls) == 2                                                            # 0 = 끔


def test_r421_band_hides_token_and_sub_rows(monkeypatch, capsys, tmp_path):
    """R421: 띠 mod(.claude/skills/token-band)가 있으면 토큰·서브 줄을 숨기고 band-lines.json 에 서브·fast 를 남김 ·
    STATUSLINE_NO_BAND=1 이면 동결 11줄 그대로 (역검증)."""
    m = _load("sl_r421", KIT / ".claude/scripts/statusline_context.py")
    (tmp_path / ".claude" / "skills" / "token-band").mkdir(parents=True)
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    g = dict(_GAUGE_FIXTURE, fast="\x1b[32mfast on\x1b[0m")
    monkeypatch.setattr(m, "extra_gauges", lambda *a, **k: dict(g))
    monkeypatch.setenv("COLUMNS", "250")
    # 2026-12-04: 상태줄은 CLAUDE_PROJECT_DIR(세션 프로젝트)를 cwd 보다 우선한다 → 실행 환경에 있으면 tmp_path 대신 그 폴더에 기록해
    #   대상 격리 검증(target-test-isolated 가 이 값을 사본으로 준다)에서만 실패했다 · 시험은 tmp_path 만 보게 지운다
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    data = json.dumps({"session_id": "t", "cwd": str(tmp_path), "workspace": {"current_dir": str(tmp_path)}})

    def render(no_band):
        monkeypatch.setenv("STATUSLINE_NO_BAND", "1" if no_band else "0")
        monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(data))
        capsys.readouterr()
        m.main()
        return capsys.readouterr().out
    # 2026-12-04: 폴더만 있고 이 세션에서 띠가 아직 안 그려졌으면(표시 없음) 토큰 줄을 그대로 보여 준다 (토큰 실종 방지)
    no_alive = render(False)
    assert "토큰" in no_alive and "서브" in no_alive
    assert (tmp_path / ".claude" / "state" / "band-lines.json").exists()   # 띠 자료는 처음부터 남김
    alive = tmp_path / ".claude" / "state" / "band-alive-t.json"
    alive.write_text("{}", encoding="utf-8")
    out = render(False)
    assert "토큰" not in out and "서브" not in out and "fast on" not in out and "이력" in out
    bl = json.loads((tmp_path / ".claude" / "state" / "band-lines.json").read_text(encoding="utf-8"))
    assert bl["sub"] and "fast on" in bl["fast"]
    old = __import__("time").time() - 3600                                # 오래된 표시(띠 꺼짐 · 1시간 전) = 다시 보임
    os.utime(alive, (old, old))
    assert "토큰" in render(False)
    alive.write_text("{}", encoding="utf-8")
    full = render(True)
    assert "토큰" in full and "서브" in full and len(full.splitlines()) == len(out.splitlines()) + 2


_W73 = ["토큰", "🧠️ 토큰", "🧠 토큰", "👨‍👩‍👧 가족", "áb", "⚠️", "⚠", "1️⃣", "✅", "😀", "ｗｉｄｅ", "é",
        "👍🏽", "🏳️‍🌈", "🧑🏾‍💻", "abc 한글 ⚠️ 1️⃣", "│ "]


def test_r375_73_width_single_source_and_fallback_matches_wcwidth():
    """73차 P1: 상태줄 _width·design-gate._cells = 정본 cell_width 하나 · wcwidth 없는 PC 의 대체 규칙도 wcwidth.wcswidth 와 같은 값
    (종전 design-gate 글자별 합: ZWJ 가족 11·⚠️ 1·키캡 1 · 대체 규칙: «á» 3·가족 13 → PC·검사기마다 │ 위치가 달랐다) · ANSI·제어 문자 0칸."""
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    import statusline_context as sc
    spec = importlib.util.spec_from_file_location("dg73", root / "design-gate.py")
    dg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dg)
    wc = pytest.importorskip("wcwidth")
    for s in _W73:
        assert sc._fallback_wcswidth(s) == wc.wcswidth(s), s
        assert sc.cell_width(s) == dg._cells(s) == wc.wcswidth(s), s
    assert sc.cell_width("\x1b[31m토큰\x1b[0m\x07") == 4 and sc.cell_width("\x1b[18G│ x") == 3
    assert sc._fallback_wcswidth("a\x07") == -1                          # wcswidth 와 같은 제어 문자 신호 (cell_width 는 제거 후 측정)


_FIXED78 = {"토큰": 4, "🧠️ 토큰": 7, "a️": 1, "⚠️": 2, "1️⃣": 2, "#️⃣": 2,
            "\U0001f468‍\U0001f469‍\U0001f467": 2, "\U0001f1f0\U0001f1f7": 2, "\U0001f1f0\U0001f1f7\U0001f1ef\U0001f1f5": 4,
            "\U0001f1f0": 2, "\U0001f44d\U0001f3fd": 2, "가\U0001f3fb": 4, "각": 2, "áb": 2, "ｗ": 2,
            "­": 1, " x": 1}


def test_r375_78_width_fixed_expectations_without_wcwidth():
    """78차: wcwidth 없이도 항상 실행되는 고정 기대값 — 별도 프로세스에서 wcwidth 를 막고(sys.modules None) 대체 규칙·정본 cell_width 측정
    (73차 시험은 importorskip 이라 의존성 없는 환경에서 통째 건너뛰었다) · ANSI·제어 문자 0칸."""
    root = Path(__file__).resolve().parents[1]
    code = ("import sys, json\n"
            "sys.modules['wcwidth'] = None\n"
            "sys.path[:0] = [%r, %r]\n"
            "import statusline_context as sc\n"
            "cases = json.loads(sys.stdin.read())\n"
            "print(json.dumps({k: [sc._fallback_wcswidth(k), sc.cell_width(k)] for k in cases}))\n") % (str(root), str(root / "lib"))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], input=json.dumps(list(_FIXED78)), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert {k: v[0] for k, v in got.items()} == _FIXED78
    assert {k: v[1] for k, v in got.items()} == _FIXED78
    sys.path.insert(0, str(root))
    import statusline_context as sc
    assert sc.cell_width("\x1b[1;31m⚠️\x1b[0m\x07 a️") == 4


def test_r375_78_fallback_matches_installed_wcwidth_broad():
    """78차: 설치된 wcwidth 와 대체 규칙 대조 (할당 글자 × 결합 6종) — wcwidth 있을 때만 · 고정 기대값은 위 시험이 별도로 보장."""
    wc = pytest.importorskip("wcwidth")
    import unicodedata as u
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    import statusline_context as sc
    bad = []
    for o in list(range(0x21, 0x7F)) + list(range(0xA0, 0x3000)) + list(range(0xAC00, 0xAC10)) + list(range(0x1F000, 0x1FB00)):
        ch = chr(o)
        if u.category(ch) == "Cn":
            continue
        for s in (ch + "️", ch, "가" + ch, ch + "⃣", "\U0001f600" + ch, "\U0001f1f0" + ch):
            if sc._fallback_wcswidth(s) != wc.wcswidth(s):
                bad.append((hex(o), s))
    assert not bad, (getattr(wc, "__version__", "?"), bad[:10], len(bad))


def test_0a5c_width_is_same_with_older_unicode_table(monkeypatch):
    """0a5cc4bd: 파이썬 3.11~3.13 의 옛 유니코드 표(괘 기호 = 한 칸)에서도 같은 폭 — 이 파이썬 표를 옛 값으로 바꿔 재현."""
    import unicodedata
    m = _load("sl_0a5c", KIT / ".claude/scripts/statusline_context.py")
    real = unicodedata.east_asian_width
    monkeypatch.setattr(unicodedata, "east_asian_width",
                        lambda c: "N" if any(a <= ord(c) <= b for a, b in m._WIDE_U16) else real(c))
    for c in "\u2630\u2637\u268a\u268f":
        assert m._fast_wcswidth(c) == 2 and m._fallback_wcswidth(c) == 2 and m._fast_wcswidth(c + "\ufe0f") == 2, hex(ord(c))
    assert m._fast_wcswidth("\u2638") == 1


def test_impact_lock_exclusive_token_and_worker_keeps_others_lock(tmp_path, monkeypatch):
    """결함 점검 12-26 22:16: 잠금을 있는지 본 뒤 open("w") 로 잡아 배타적이지 않았고, 워커가 주인 확인 없이 지워
    120초 넘긴 앞 작업이 뒤 작업의 잠금을 없앴다 → O_EXCL + 표식 · 워커는 자기 표식일 때만 지움."""
    s = tmp_path / ".claude" / "scripts"
    s.mkdir(parents=True)
    (s / "core_mod.py").write_text("X = 1\n", encoding="utf-8")
    st = tmp_path / ".claude" / "state"
    st.mkdir()
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: calls.append(a))
    SL._impact_dependents(str(tmp_path), [".claude/scripts/core_mod.py"])
    lk = st / "impact-deps-running"
    tok = lk.read_text(encoding="utf-8").strip()
    assert len(calls) == 1 and calls[0][0][-1] == tok        # 표식을 워커에 넘김
    lk.write_text("다른-작업-표식", encoding="utf-8")          # 뒤 작업이 잠금을 다시 잡은 상황
    monkeypatch.setattr(SL, "_git_changes", lambda cwd: [])
    SL._impact_worker(str(tmp_path), tok)
    assert lk.exists()                                         # 남의 잠금은 그대로
    lk.write_text(tok, encoding="utf-8")
    SL._impact_worker(str(tmp_path), tok)
    assert not lk.exists()                                     # 자기 잠금은 지움
