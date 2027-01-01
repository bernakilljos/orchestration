"""12-25 사용자 «전파는 모든 솔루션에 동적으로» (B12 #2·#3·#4·#5).
#5 재발 방지: 운영 코드(.claude/scripts·.claude/hooks·plugins·setup)에 솔루션 이름·경로가 들어가면 실패 (주석·설명 문자열·_why/_note 키 제외).
#2·#3·#4: 대상은 등록 목록(merge-targets.txt) 정본에서 읽고, 보고는 «등록 N개 중 성공 n · 건너뜀 n · 실패 n» + 이름과 이유 ·
이름이 다른 가짜 솔루션 3개(Python / Java / 시험 없음)를 모두 세고, 새로 등록한 4번째도 자동 포함."""
import ast
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import paths  # noqa: E402


def _load(name, rel):
    sp = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


# ── #5 이름 검사 ──
# 검사할 이름 = 이 PC 에 등록된 대상 폴더 이름 + 이미 알려진 솔루션 이름 (시험 코드는 운영 코드가 아니라 이름을 적어도 됨)
_KNOWN = ("IFRS_PJT", "ICMAI_PJT", "IFRS", "ICMAI", "INotification", "AiTokenDash", "lottoclaude", "RMS_PJT")


def _names() -> list:
    ns = {t.name for t in paths.registered_targets(ROOT) if len(t.name) >= 4} | set(_KNOWN)
    return sorted(ns, key=len, reverse=True)


def _py_strings(src: str):
    """실행되는 문자열 상수만 (모듈·함수·클래스 설명 문자열과 문장으로 홀로 선 문자열 = 주석 취급 제외)."""
    tree = ast.parse(src)
    doc = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant) and isinstance(n.value.value, str):
            doc.add(id(n.value))
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc:
            yield n.lineno, n.value


def _json_values(obj, key=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).startswith("_"):
                continue                       # _why·_note·_comment = 설명
            yield from _json_values(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from _json_values(v, key)
    elif isinstance(obj, str):
        yield 0, obj


def _sh_lines(src: str, comment=("#", "::", "REM ", "rem ")):
    """주석 줄 제외 (12-25 B12 D13: 언어별 주석 머리 — JS/TS //·/*·* · VBS ' · YAML #)."""
    for i, ln in enumerate(src.splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith(comment):
            continue
        yield i, re.sub(r"\s#\s.*$", "", s)


_COMMENT_HEADS = {".js": ("//", "/*", "*"), ".mjs": ("//", "/*", "*"), ".cjs": ("//", "/*", "*"), ".ts": ("//", "/*", "*"),
                  ".vbs": ("'", "REM ", "rem "), ".yml": ("#",), ".yaml": ("#",), ".toml": ("#",)}


def _ops_files():
    # 12-25 설계 검증 N1: 배포 틀·설정·플러그인 정의도 전파되는 운영 파일
    out = subprocess.run(["git", "ls-files", ".claude/scripts", ".claude/hooks", ".claude/config", "plugins", "setup/modules",
                          "setup/scripts", "setup/templates", ".claude/settings.json", ".claude-plugin"],
                         cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8").stdout.split("\n")
    return [f for f in out if f and "/tests/" not in f
            and f.endswith((".py", ".sh", ".ps1", ".bat", ".cmd", ".json") + tuple(_COMMENT_HEADS))]   # D13: js·ts·vbs·yml 도


def find_names(root: Path, files: list, names: list) -> list:
    rx = re.compile("|".join(re.escape(n) for n in names), re.I)
    hits = []
    for f in files:
        p = root / f
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not rx.search(src):
            continue
        try:
            if f.endswith(".py"):
                items = _py_strings(src)
            elif f.endswith(".json"):
                items = _json_values(json.loads(src))
            elif Path(f).suffix.lower() in _COMMENT_HEADS:
                items = _sh_lines(src, _COMMENT_HEADS[Path(f).suffix.lower()])
            else:
                items = _sh_lines(src)
            for ln, text in items:
                m = rx.search(text)
                if m:
                    hits.append(f"{f}:{ln}: {m.group(0)}")
        except (SyntaxError, ValueError):
            # N1: 문법 오류인 .py/.json 을 통째로 건너뛰던 것 → 줄 단위 검사로 대신 (주석 제외 규칙은 셸과 같음)
            for ln, text in _sh_lines(src):
                m = rx.search(text)
                if m:
                    hits.append(f"{f}:{ln}: {m.group(0)} (문법 해석 실패 · 줄 단위)")
    return hits


def test_ops_code_has_no_solution_names():
    hits = find_names(ROOT, _ops_files(), _names())
    assert hits == [], "운영 코드에 솔루션 이름·경로 (등록 목록 merge-targets.txt 정본에서 읽을 것):\n" + "\n".join(hits[:30])


def test_checker_catches_injected_name(tmp_path):
    """검사기 역검증: 실행 문자열에 이름을 넣으면 잡고, 주석·설명 문자열·_why 는 잡지 않는다."""
    _w = lambda rel, t: ((tmp_path / rel).parent.mkdir(parents=True, exist_ok=True), (tmp_path / rel).write_text(t, encoding="utf-8"))
    _w("a.py", '"""IFRS 설명"""\n# ICMAI 주석\nTARGETS = ["C:/IFRS_PJT"]\n')
    _w("b.json", '{"_why": "IFRS", "path": "C:/ICMAI_PJT"}')
    _w("c.sh", '# IFRS\necho ok  # ICMAI\ncp x C:/IFRS_PJT\n')
    hits = find_names(tmp_path, ["a.py", "b.json", "c.sh"], list(_KNOWN))
    assert sorted(h.split(":")[0] for h in hits) == ["a.py", "b.json", "c.sh"]
    assert len(hits) == 3


# ── #2·#3·#4 등록 목록 기반 동적 처리 ──
def _register(kit: Path, targets: list) -> None:
    st = kit / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "merge-targets.txt").write_text("\ufeff" + "\n".join(str(t) for t in targets) + "\n", encoding="utf-8")


def _fake_solutions(tmp: Path) -> list:
    py = tmp / "sol_alpha"                                   # Python · backend/tests
    (py / "backend" / "tests").mkdir(parents=True)
    (py / "backend" / "tests" / "test_a.py").write_text("def test_a():\n    assert 1\n", encoding="utf-8")
    jv = tmp / "sol_bravo"                                   # Java · Maven
    (jv / "src" / "test" / "java").mkdir(parents=True)
    (jv / "pom.xml").write_text("<project/>\n", encoding="utf-8")
    nt = tmp / "sol_charlie"                                 # 시험 없음
    nt.mkdir()
    (nt / "main.py").write_text("print(1)\n", encoding="utf-8")
    return [py, jv, nt]


def test_registered_targets_counts_all_three_and_new_fourth(tmp_path):
    kit = tmp_path / "kit"
    sols = _fake_solutions(tmp_path)
    _register(kit, sols + [sols[0]])                         # 중복 줄 = 한 번만
    assert [p.name for p in paths.registered_targets(kit)] == ["sol_alpha", "sol_bravo", "sol_charlie"]
    d = tmp_path / "sol_delta"
    d.mkdir()
    _register(kit, sols + [d])
    assert [p.name for p in paths.registered_targets(kit)] == ["sol_alpha", "sol_bravo", "sol_charlie", "sol_delta"]


def test_merge_all_summary_counts_every_registered_target():
    mtt = _load("mtt_names", ".claude/scripts/merge-to-target.py")
    reg = ["X:/sol_alpha", "X:/sol_bravo", "X:/sol_charlie", "X:/sol_delta"]
    res = {"X:/sol_alpha": {"status": "ok"}, "X:/sol_bravo": {"status": "failed", "reason": "Maven 없음"},
           "X:/sol_charlie": {"status": "skipped", "reason": "경로 없음"}}
    s = mtt._all_summary(reg, res)
    assert s.startswith("=== 등록 4개 중 성공 1 · 건너뜀 1 · 실패 2")
    for n in ("sol_alpha", "sol_bravo", "sol_charlie", "sol_delta"):
        assert n in s
    assert "결과 없음" in s and "Maven 없음" in s and "경로 없음" in s


def test_integrated_audit_summary_not_fixed_two():
    ia = _load("ia_names", ".claude/scripts/integrated-audit.py")
    r8 = {"targets": {"X:/sol_alpha": {"status": "ok"}, "X:/sol_bravo": {"status": "ok"},
                      "X:/sol_charlie": {"status": "skipped", "reason": "경로 없음"}},
          "target_counts": {"registered": 3, "ok": 2, "skipped": 1, "failed": 0}}
    s = ia.propagation_summary(r8)
    assert s.startswith("등록 3개 중 성공 2 · 건너뜀 1 · 실패 0")
    assert "sol_charlie(skipped · 경로 없음)" in s
    assert "2/2" not in s


def _audit_data(ok):
    """integrated-audit 측정값 한 벌 — ok=False 면 원장 시험(T11)·전체 시험·화면 출력이 실패한 상태."""
    good = {"status": "✅"}
    return {"R1": {"checks": {"retrieval": good}},
            "R2": {"checks": {"status_dist": {"total": 1, "by_status": {}}, "evidence_integrity": {"status": "✅", "no_evidence": 0}, "deferred_integrity": good,
                              "gate_runs": {"exit": 0}, "gate_blocks_fake_completion": {"pass": ok}}},
            "R3": {"hook_exists": True, "rule_exists": True, "golden_T11_pass": ok, "golden_T13_pass": True, "standing_gate_exit": 0},
            "R4": {"codex_routing": {"returned_codex": True}, "codex_cli_available": True, "codex_tasks_7d": {}, "web_search_used_this_session": False, "status": ""},
            "R5": {"NEW_this_cycle": {"scripts": [], "commands": []}, "REMOVE_safe": {"list": []}},
            "R6": {"recurrence": {"dev": {"status": "normal", "rate_pct": 1}}, "hardcoded": {"status": "PASS", "total_hits": 0}}, "R7": {"render_ok": ok, "line_count": 11},
            "R8": {"skip_parts_present": True, "dry_run_works": True, "backup_dirs": [],
                   "target_counts": {"registered": 1, "ok": 1, "skipped": 0, "failed": 0}},
            "R9": {"drift_status": "", "freeze_rule_exists": True, "manifest_exists": True, "golden_pass": ok, "status": "✅" if ok else "⚠"},
            "R10": {"tests": {"T11": "PASS" if ok else "FAIL"}, "pass_count": int(ok), "total": 1}}


def test_integrated_audit_verdict_follows_measurements():
    """01-01: 판정표가 고정 글자라 시험이 실패해도 «FAILED: 0건» 이었다."""
    ia = _load("ia_verdict", ".claude/scripts/integrated-audit.py")
    bad = ia.gen_report(_audit_data(False))
    assert "**종합 판정**: **FAILED**" in bad and "- FAILED: 5건" in bad      # R2·R3·R7·R9·R10
    good = ia.gen_report(_audit_data(True))
    assert "**종합 판정**: **PARTIAL**" in good and "- FAILED: 0건" in good
    # 손으로 적어 둔 옛 내용은 이번 측정값처럼 보이지 않는다 (제목 3·10·11절, 표 4절, 1절 세 줄)
    assert "이번 사이클" not in good and good.count("2026-10-19 기록") == 7
    assert "Web 검색 사용: 미측정" in good

    def axis(key, **change):
        d = _audit_data(True)
        d[key] = {**d[key], **change}
        return ia.axis_status(d)[key][1]

    for k in ("R2", "R3", "R6", "R8"):
        assert axis(k).startswith("✅"), axis(k)
    # 측정값이 나쁘거나 못 잰 것이 있으면 통과가 아니다
    assert axis("R6", recurrence={"dev": {"status": "danger", "rate_pct": 85.7}}).startswith("⚠")
    assert axis("R6", hardcoded={"status": "WARN", "total_hits": 81}).startswith("⚠")
    assert axis("R8", target_counts={"registered": 2, "ok": 1, "skipped": 1, "failed": 0}).startswith("⚠")
    assert axis("R8", **{"X:/sol_alpha": {"kit_state_leaked": True}}).startswith("⚠")
    assert axis("R3", hook_exists=False).startswith("❌")
    r2 = _audit_data(True)["R2"]["checks"]
    assert axis("R2", checks={**r2, "evidence_integrity": {"no_evidence": 3}}).startswith("⚠")


@pytest.mark.parametrize("routed,mark", [(True, "라우팅 ✅"), (False, "❌ 라우팅 실패")])
def test_integrated_audit_codex_summary_follows_routing(monkeypatch, routed, mark):
    """01-01: 라우팅이 실패해도 «종합: … 라우팅 ✅» 가 출력되던 것."""
    ia = _load("ia_codex", ".claude/scripts/integrated-audit.py")
    monkeypatch.setattr(ia, "DB", ":memory:")
    monkeypatch.setattr(ia, "_run", lambda *a, **k: (0, '{"ai": "codex"}', "") if routed else (1, "", "죽음"))
    assert mark in ia.r4_codex()["status"]


def test_integrated_audit_quality_and_screen_summary_follow_measurements(tmp_path, monkeypatch):
    """01-01: 기록 파일이 없어도 «재발률 데이터 저장», 라벨이 빠져도 «라벨 전수 노출» 이던 것."""
    ia = _load("ia_quality", ".claude/scripts/integrated-audit.py")
    monkeypatch.setattr(ia, "ROOT", tmp_path)
    assert ia.r6_quality()["status"] == "⚠ 재발률 기록 미측정 · 하드코딩 감사 기록 미측정"

    class Out:
        returncode, stdout = 0, "토큰\n" * 8
    monkeypatch.setattr(ia.subprocess, "run", lambda *a, **k: Out)
    got = ia.r7_statusline()["status"]
    assert got.startswith("⚠") and "디자인" in got and "토큰" not in got


def test_integrated_audit_propagation_summary_counts_backups(tmp_path, monkeypatch):
    """01-01: 백업 폴더가 하나도 없어도 «백업 디렉토리 존재» 로 적던 것."""
    import paths as real
    ia = _load("ia_backup", ".claude/scripts/integrated-audit.py")
    sols = [tmp_path / "sol_alpha", tmp_path / "sol_bravo"]
    for s in sols:
        s.mkdir()
    monkeypatch.setattr(real, "registered_targets", lambda *a, **k: sols)
    monkeypatch.setattr(ia, "_run", lambda *a, **k: (0, "", ""))
    assert ia.r8_propagation()["status"].endswith("백업 폴더 있는 대상 0곳")
    (sols[0] / ".claude" / "backups").mkdir(parents=True)
    assert ia.r8_propagation()["status"].endswith("백업 폴더 있는 대상 1곳")


def test_final_verification_checks_paths_and_partial(tmp_path, monkeypatch):
    """01-01: 증거 경로는 확인 없이 PASS, 부분 통과가 있어도 최종 PASS 였다."""
    fv = _load("fv_verdict", ".claude/scripts/final-verification.py")
    assert fv.check7_evidence_paths()["status"] == "PASS"
    checks = {f"check{i}": {"status": "PASS"} for i in range(1, 8)}
    assert "**최종**: **PASS**" in fv.gen_report(checks)
    assert "**최종**: **PARTIAL**" in fv.gen_report({**checks, "check4": {"status": "PARTIAL"}})
    monkeypatch.setattr(fv, "ROOT", tmp_path)
    assert fv.check7_evidence_paths()["status"] == "FAIL"


def test_keep_hold_uses_registered_names(tmp_path, monkeypatch):
    kit = tmp_path / "kit"
    sols = _fake_solutions(tmp_path)
    _register(kit, sols)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(kit))
    rl = _load("rl_names", ".claude/scripts/request-ledger.py")
    rx = rl._keep_hold_rx()
    assert rx.search("게이트 끝난 뒤 sol_bravo 에서 실측")
    assert not rx.search("게이트 끝난 뒤 단독 실측")
    d = tmp_path / "sol_delta"
    d.mkdir()
    _register(kit, sols + [d])
    assert rl._keep_hold_rx().search("게이트 뒤 sol_delta 확인")      # 새로 등록한 4번째도 자동


def test_audit_r8_reads_registered_targets(tmp_path, monkeypatch):
    """integrated-audit r8 이 등록 목록의 대상 전부를 센다 (없는 경로 = 건너뜀) — 고정 두 경로 아님."""
    ia = _load("ia_names2", ".claude/scripts/integrated-audit.py")
    kit = tmp_path / "kit"
    sols = _fake_solutions(tmp_path)
    _register(kit, sols + [tmp_path / "sol_missing"])
    monkeypatch.setattr(ia, "ROOT", kit)
    monkeypatch.setattr(ia, "_run", lambda *a, **k: (0, "", ""))
    out = ia.r8_propagation()
    assert out["target_counts"] == {"registered": 4, "ok": 3, "skipped": 1, "failed": 0}
    assert set(Path(t).name for t in out["targets"]) == {"sol_alpha", "sol_bravo", "sol_charlie", "sol_missing"}


def test_checker_covers_script_languages(tmp_path):
    """D13: JS·VBS·YAML 실행 줄에 넣은 이름도 잡고, 각 언어 주석 줄은 잡지 않는다."""
    files = {"a.js": "// IFRS_PJT 주석\nconst p = 'C:/IFRS_PJT';\n", "b.vbs": "' ICMAI_PJT 주석\nx = \"ICMAI_PJT\"\n",
             "c.yml": "# IFRS 주석\npath: IFRS_PJT\n"}
    for rel, t in files.items():
        (tmp_path / rel).write_text(t, encoding="utf-8")
    hits = find_names(tmp_path, list(files), ["IFRS_PJT", "ICMAI_PJT", "IFRS"])
    assert sorted(h.split(":")[0] for h in hits) == ["a.js", "b.vbs", "c.yml"], hits
    assert all(":2:" in h for h in hits), hits



def test_unparsable_file_still_scanned(tmp_path):
    """N1: 문법 오류 파일은 통째로 건너뛰었다."""
    (tmp_path / "bad.py").write_text("x = (\nname = 'zeta_target_pjt'\n", encoding="utf-8")
    (tmp_path / "bad.json").write_text('{"a": "zeta_target_pjt",', encoding="utf-8")
    hits = find_names(tmp_path, ["bad.py", "bad.json"], ["zeta_target_pjt"])
    assert len(hits) == 2, hits
