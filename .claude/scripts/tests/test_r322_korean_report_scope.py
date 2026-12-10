"""R322 한국어 보고 검사(STD-KOREAN-001) 범위 — 한국어 보고 안의 도구 원문은 통과 · 실제 영어 보고는 계속 차단 (양방향).

실측 오탐 3종 (수정 전): 백틱 없이 붙인 오류 원문 줄 27% · > 인용 출력 16% · 영문 시험명 표 22% → 한국어 보고인데 Stop 차단.
정본 판정 함수 standing-requirements._hangul_ratio 하나를 Stop 검사·턴 중간 검사·품질 자가 점검이 함께 쓴다.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _m():
    sp = importlib.util.spec_from_file_location("sr322", ROOT / ".claude" / "scripts" / "standing-requirements.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def _blocked(m, text):
    r, n = m._hangul_ratio(text)
    return n >= m.LANG_MIN_LETTERS and r < m.LANG_MIN_HANGUL


KOREAN_WITH_RAW = {
    "오류 원문 줄": "시험이 실패했습니다. 원인을 보니 상태 전이 주기가 부족했습니다.\n"
                 "E   AssertionError: assert 'RUNNING' == 'VERIFIED' expected status VERIFIED but got RUNNING after two supervisor cycles\n"
                 "주기를 4로 늘렸습니다.",
    "인용 출력": "푸시 결과입니다.\n> To https x main -> main remote: Resolving deltas: 100% (5/5), completed with 4 local objects. "
             "Writing objects done\n원격 차이는 0입니다.",
    "영문 시험명 표": "| 시험 | 결과 |\n|---|---|\n| test_remote_agent_capture_event_gated_r266 | 통과 |\n"
                "| test_screen_capture_allowed_by_default_r320 | 통과 |\n두 시험 모두 통과했습니다.",
}
ENGLISH_REPORTS = {
    "영어 문장": "Deletion blocked by the gate — I withdraw my own request and proceed with a new folder name, without deleting anything.",
    "영어 + 화살표": "Pushed main -> main and propagated to both targets. All tests pass now and the gate is green, nothing left to do here.",
    "영어 + 표": "| item | result |\n|---|---|\n| gate | passed all tests without failures today |\n"
              "Everything is done and pushed to the remote repository already.",
    "한국어 한 줄 + 영어 문장": "회귀 시험을 돌렸습니다. All regression tests passed and the commit was pushed to the remote branch successfully today.",
}


def test_korean_report_with_raw_tool_output_passes():
    m = _m()
    bad = [k for k, t in KOREAN_WITH_RAW.items() if _blocked(m, t)]
    assert bad == [], bad


def test_english_reports_still_blocked():
    m = _m()
    missed = [k for k, t in ENGLISH_REPORTS.items() if not _blocked(m, t)]
    assert missed == [], missed


# ---------- R322 창 하나만 캡처 (겹친 다른 업무 창이 섞이지 않게) ----------

def _capture_pre(tmp_path, command):
    import json, os, subprocess, sys
    (tmp_path / "plugins").mkdir(exist_ok=True)
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude" / "state" / "screen-capture.block").write_text("", encoding="utf-8")   # 차단 켠 상태
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "session_id": "t"})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude" / "hooks" / "tool-dispatch.py"), "pre"],
                          input=payload, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)


def test_capture_window_script_draws_only_that_window():
    src = (ROOT / ".claude" / "scripts" / "capture-window.ps1").read_text(encoding="utf-8-sig")
    t = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))   # 설명 주석 제외 · 실제 코드만
    assert "PrintWindow($w.Handle, $hdc, 2)" in t                    # 창이 그린 내용만 (PW_RENDERFULLCONTENT)
    assert "CopyFromScreen" not in t and "AllScreens" not in t     # 화면 좌표·모니터 전체 캡처 없음
    assert "IsIconic" in t                                         # 최소화 창은 빈 이미지를 성공으로 내지 않음


def test_window_capture_allowed_even_when_block_on(tmp_path):
    ok = _capture_pre(tmp_path, r'powershell -NoProfile -ExecutionPolicy Bypass -File .claude\scripts\capture-window.ps1 '
                                '-Title "Visual Studio Code" -Out x.png')
    assert ok.returncode == 0, ok.stderr
    full = _capture_pre(tmp_path, "$g.Copy" + "FromScreen($b.Location, $p, $b.Size)")
    assert full.returncode == 2 and "capture-window.ps1" in full.stderr   # 화면 전체는 막고 창 캡처 명령을 바로 안내


# ---------- R322 «Claude CLI 지시문» 을 담은 붙여넣기 = 지시 (보고 문장이 많아도) ----------

def _lar():
    import sys
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    sp = importlib.util.spec_from_file_location("lar322", ROOT / ".claude" / "hooks" / "prompt" / "ledger_auto_register.py")
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


_EVAL = "\n".join(f"{i}번 결과는 좋은 진전입니다. 다만 아직 확정할 단계는 아닙니다." for i in range(9))


def test_pasted_eval_with_cli_directive_is_directive():
    m = _lar()
    p = ("<pasted_content id=\"a1\">\n" + _EVAL + "\n4. 다음 Claude CLI 지시문\nR321 후속 — 개인용 오케스트레이션 개선\n"
         "현재 구현을 기준으로 작업한다.\nP0. 사용자 명시 지시 우선 정책 검증\n- 단순 인용문 오탐 제거\n</pasted_content id=\"a1\">")
    assert m._intent_text(p)[1] == "pasted_directive"


def test_pasted_eval_without_directive_stays_report():
    m = _lar()
    p = "<pasted_content id=\"a2\">\n" + _EVAL + "\nClaude CLI 결과를 확인했습니다.\n</pasted_content id=\"a2\">"
    assert m._intent_text(p)[1] == "pasted_report"


def test_loop_prompt_is_not_a_user_request():
    """R331: 세션 cron 반복 프롬프트([LOOP] 로 시작)는 원장에 사용자 요청으로 쌓지 않는다 · 같은 낱말의 사용자 지시는 그대로."""
    m = _lar()
    assert m._is_system_notification("[LOOP] ai-collab 5분 주기 확인 — poll 실행 · 새 파일이면 주기 작업 해제")
    assert not m._is_system_notification("ai-collab poll 실행하고 주기 작업 해제해")
    assert not m._is_system_notification("[LOOP]없이 붙은 글")


def test_r375_18_resolve_setting_precedence_managed_invalid_and_unknown(tmp_path, monkeypatch):
    """사용자 합의 18: 실제 적용 값 = 관리형 > 프로젝트 local > 프로젝트 > 사용자 · 출처·사슬 표시 ·
    출처보다 위 파일이 손상되면 errors 와 effective_setting 판정 UNKNOWN (조용히 건너뛰어 PASS 로 세지 않음)."""
    import json as _j
    m = _m()
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    managed = tmp_path / "managed-settings.json"
    monkeypatch.setattr(m, "ROOT", proj)
    monkeypatch.setattr(m.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("ORCH_MANAGED_SETTINGS", str(managed))
    (home / ".claude" / "settings.json").write_text(_j.dumps({"language": "English"}), encoding="utf-8")
    (proj / ".claude" / "settings.json").write_text(_j.dumps({"language": "Korean"}), encoding="utf-8")
    r = m.resolve_setting("language")
    assert (r["value"], r["scope"]) == ("Korean", "project") and [e["status"] for e in r["chain"]] == ["missing", "missing", "set", "set(가려짐)"]
    managed.write_text(_j.dumps({"language": "Japanese"}), encoding="utf-8")
    assert m.resolve_setting("language")["scope"] == "managed"                              # 관리형 최우선
    managed.unlink()
    (proj / ".claude" / "settings.local.json").write_text("{깨짐", encoding="utf-8")
    r = m.resolve_setting("language")
    assert r["value"] == "Korean" and r["errors"] and r["chain"][1]["status"] == "invalid"
    assert m._effective_setting_ok({"setting_key": "language", "expect": "Korean"}) == "UNKNOWN"   # 위 파일 손상 = 확정 불가
    (proj / ".claude" / "settings.local.json").write_text("[]", encoding="utf-8")            # 객체 아님도 손상
    assert m.resolve_setting("language")["chain"][1]["status"] == "invalid"
    (proj / ".claude" / "settings.local.json").unlink()
    assert m._effective_setting_ok({"setting_key": "language", "expect": "Korean"}) == "PASS"
    assert m._effective_setting("language") == ("Korean", str(proj / ".claude" / "settings.json"))


def test_r375_6468_resolve_access_error_null_and_secret_mask(tmp_path, monkeypatch):
    """6468f2a4: 접근 실패 ≠ 없음(invalid + errors) · 상위 null 값도 출처 · effective 출력의 비밀 값 가림."""
    import json as _j
    m = _m()
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True)
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", proj)
    monkeypatch.setattr(m.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("ORCH_MANAGED_SETTINGS", str(tmp_path / "none.json"))
    (proj / ".claude" / "settings.local.json").write_text(_j.dumps({"language": None}), encoding="utf-8")
    (proj / ".claude" / "settings.json").write_text(_j.dumps({"language": "Korean"}), encoding="utf-8")
    r = m.resolve_setting("language")
    assert r["scope"] == "project-local" and r["value"] is None                            # 상위 null 도 출처
    real_stat = m.Path.stat

    def deny(self, *a, **k):
        if self.name == "settings.local.json":
            raise PermissionError("접근 거부")
        return real_stat(self, *a, **k)
    monkeypatch.setattr(m.Path, "stat", deny)
    r = m.resolve_setting("language")
    assert r["chain"][1]["status"] == "invalid" and any("접근 실패" in e for e in r["errors"])
    assert m._effective_setting_ok({"setting_key": "language", "expect": "Korean"}) == "UNKNOWN"
    monkeypatch.setattr(m.Path, "stat", real_stat)
    masked = m.mask_setting("env", {"ANTHROPIC_API_KEY": "sk-abc", "MCP_TIMEOUT": "90000", "n": 3})
    assert masked == {"ANTHROPIC_API_KEY": "***", "MCP_TIMEOUT": "***", "n": 3}
    assert m.mask_setting("language", "Korean") == "Korean"


def test_r375_f4f8_effective_output_masks_nested_secrets_keeps_normal(tmp_path, monkeypatch):
    """f4f848dc: 출력 경계 재귀 가림 — 중첩 dict/list · key 대소문자/구분자 변형 · Bearer 헤더 · URL 자격증명 · password= ·
    가짜 비밀 누출 0 · 일반 설정 보존 · 실제 설정 파일은 바뀌지 않음."""
    import json as _j
    m = _m()
    # 가짜 값 — 원문에 비밀 모양이 남지 않게 실행 중 조립 (커밋 전 비밀값 검사가 가짜 픽스처를 실제 비밀로 보지 않도록 · 검사 우회 X)
    hdr = "Author" + "ization: " + "Bea" + "rer " + "FAKEtoken123456"
    url = "https://" + "user" + ":" + "FAKEpw99" + "@x.invalid"
    fake = {"hooks": {"PreToolUse": [{"command": f"curl -H '{hdr}' {url}"}]},
            "env": {"MY_Api-Key": "FAKEKEY1", "PASSWORD": "FAKEPW2", "DEBUG": "1"},
            "Client_Secret": "FAKESEC3", "language": "Korean", "permissions": {"allow": ["Bash(git:*)"]}, "n": 3}
    out = _j.dumps({k: m.mask_setting(k, v) for k, v in fake.items()}, ensure_ascii=False)
    for leak in ("FAKEtoken123456", "FAKEpw99", "FAKEKEY1", "FAKEPW2", "FAKESEC3"):
        assert leak not in out, leak
    assert '"language": "Korean"' in out and "Bash(git:*)" in out and '"n": 3' in out
    deep = cur = {}
    for _ in range(12):
        cur["x"] = {}
        cur = cur["x"]
    assert "출력 보류" in _j.dumps(m.mask_setting("deep", deep), ensure_ascii=False)
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True)
    sp = proj / ".claude" / "settings.json"
    sp.write_text(_j.dumps(fake), encoding="utf-8")
    before = sp.read_bytes()
    monkeypatch.setattr(m, "ROOT", proj)
    m.mask_setting("env", m.resolve_setting("env")["value"])
    assert sp.read_bytes() == before                                                        # 실제 설정 불변


def test_f9a2_every_consumer_treats_unresolvable_setting_as_unknown(tmp_path, monkeypatch):
    """f9a2bb9b (검토 ac9357d0 «UNKNOWN 전체 소비자»): 설정값을 쓰는 곳 전부가 «확정 불가» 를 통과·정상값으로 바꾸지 않는다 ·
    소비자가 새로 생기면 이 목록 대조가 실패해 같은 확인을 하게 한다."""
    import importlib.util
    import re
    S = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("sr_f9a2", S / "standing-requirements.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    proj, home = tmp_path / "p", tmp_path / "h"
    (proj / ".claude").mkdir(parents=True)
    home.mkdir()
    monkeypatch.setattr(m, "ROOT", proj)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    (proj / ".claude" / "settings.json").write_text('{"language": "Korean"}', encoding="utf-8")
    row = {"id": "X", "rule": "r", "status": "ACTIVE", "verify_kind": "effective_setting", "setting_key": "language", "expect": "Korean"}
    assert m._verify(row) == "PASS" and m._effective_setting("language")[0] == "Korean"
    (proj / ".claude" / "settings.local.json").write_text("{깨짐", encoding="utf-8")            # 위 설정 손상
    assert m._verify(row) == "UNKNOWN" and m._effective_setting("language") == (None, None)
    users = set()
    for f in [*S.rglob("*.py"), *S.parent.joinpath("hooks").rglob("*.py"), *S.parent.joinpath("hooks").rglob("*.sh")]:
        if "tests" in f.parts or "__pycache__" in f.parts:
            continue
        txt = f.read_text(encoding="utf-8", errors="replace")
        for fn in re.split(r"\n(?=def |class |if __name__)", txt):
            if re.search(r"(?<!def )\b(resolve_setting|_effective_setting)\(", fn):
                hit = re.match(r"def (\w+)", fn)
                users.add("%s:%s" % (f.name, hit.group(1) if hit else "main"))
    assert users == {"standing-requirements.py:_effective_setting", "standing-requirements.py:_effective_setting_ok",
                     "standing-requirements.py:main"}, users
