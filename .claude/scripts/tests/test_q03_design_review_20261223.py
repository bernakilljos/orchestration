"""Q03 W6 — design-gate.py 디자인 검증 절차 명령 고정 (실제 캡처 없음 · 시험 PNG 는 직접 만든 이미지).

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 4.3 · § 4.4 · § 7 W6
대상 스크립트 = 환경 변수 Q03_DESIGN_GATE (역검증: HEAD 판은 명령이 없어 실패 · «평가자 수» 조건을 뺀 변형본에서 PARTIAL 시험 실패).
기록 위치 = DESIGN_REVIEW_ROOT · PNG = DESIGN_REVIEW_PNG_ROOT · 평가 기준 = DESIGN_REVIEW_MANIFEST (모두 임시 폴더).
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
DG = Path(os.environ.get("Q03_DESIGN_GATE") or KIT / ".claude" / "scripts" / "design-gate.py")
RUBRIC = {"layout_alignment": 15, "spacing_density": 10, "typography": 10, "color_contrast": 15,
          "component_consistency": 15, "state_screens": 10, "responsive": 10, "accessibility": 15}
FULL = dict(RUBRIC)


def _load():
    spec = importlib.util.spec_from_file_location("dg_q03", str(DG))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def dg(tmp_path, monkeypatch):
    monkeypatch.setenv("DESIGN_REVIEW_ROOT", str(tmp_path / "evidence"))
    monkeypatch.setenv("DESIGN_REVIEW_PNG_ROOT", str(tmp_path / "png"))
    man = tmp_path / "manifest.json"
    man.write_text(json.dumps({"design_review": {"rubric": RUBRIC, "min_reviewers": 2, "pass_score": 98, "trigger_pct": 50}}),
                   encoding="utf-8")
    monkeypatch.setenv("DESIGN_REVIEW_MANIFEST", str(man))
    return _load()


def _png(tmp_path, name, color):
    from PIL import Image
    p = tmp_path / name
    im = Image.new("RGB", (32, 24), color)
    im.putpixel((3, 3), (255 - color[0], 0, 0))       # 한 가지 색뿐인 그림은 빈 화면(blank)으로 기록돼 점수에 들지 않는다 (12-30)
    im.save(p)
    return str(p)


def _setup(dg, tmp_path, n=2):
    sids = [dg.add_screen("kit", "route", f"/page{i}")["id"] for i in range(n)]
    for i, s in enumerate(sids):
        dg.record_capture("kit", s, _png(tmp_path, f"p{i}.png", (10 * i, 20, 30)), "c1", masked=(i == 0))
    return sids


def test_screen_id_stable(dg):
    a = dg.screen_id("kit", "route", "/Admin/Users")
    assert a == dg.screen_id("kit", "route", "admin users ") == "kit:route:admin-users"
    assert dg.screen_id("kit", "error", "") == "kit:error:root"
    with pytest.raises(ValueError):
        dg.screen_id("kit", "banner", "/x")


def test_same_png_not_rerecorded(dg, tmp_path):
    sid = dg.add_screen("kit", "menu", "/main")["id"]
    png = _png(tmp_path, "a.png", (1, 2, 3))
    assert dg.record_capture("kit", sid, png, "c1")["recorded"] is True
    assert dg.record_capture("kit", sid, png, "c1")["recorded"] is False
    assert len(dg._jsonl(dg._pdir("kit") / "captures.jsonl")) == 1
    with pytest.raises(ValueError):
        dg.record_capture("kit", "kit:menu:unknown", png, "c1")


def test_pack_missing_and_masked(dg, tmp_path):
    sids = _setup(dg, tmp_path)
    extra = dg.add_screen("kit", "modal", "/confirm")["id"]
    pack = dg.build_pack("kit", "c1")
    assert pack["missing"] == [extra]
    assert [e["screen_id"] for e in pack["external"]] == [sids[0]] and pack["excluded_unmasked"] == [sids[1]]
    assert "승인 대기" in pack["external_publish"]


def test_one_reviewer_partial(dg, tmp_path):
    sids = _setup(dg, tmp_path)
    for s in sids:
        dg.record_review("kit", s, "c1", "claude", FULL, RUBRIC)
    r = dg.score_product("kit", "c1", RUBRIC, 2)
    assert r["status"] == "PARTIAL" and "score" not in r and sorted(r["unverified"]) == sorted(sids)


def test_coverage_below_100_partial(dg, tmp_path):
    sids = _setup(dg, tmp_path)
    for by in ("claude", "chatgpt"):
        dg.record_review("kit", sids[0], "c1", by, FULL, RUBRIC)
    r = dg.score_product("kit", "c1", RUBRIC, 2)
    assert r["status"] == "PARTIAL" and r["unverified"] == [sids[1]] and r["coverage"]["pct"] == 50.0


def test_full_coverage_scores_and_verdict(dg, tmp_path):
    sids = _setup(dg, tmp_path)
    low = dict(FULL, accessibility=5)
    for s in sids:
        dg.record_review("kit", s, "c1", "claude", FULL, RUBRIC)
        dg.record_review("kit", s, "c1", "chatgpt", low, RUBRIC)
    r = dg.score_product("kit", "c1", RUBRIC, 2)
    assert r["status"] == "FAIL" and r["score"] == 95.0 and r["coverage"]["pct"] == 100.0
    for s in sids:                                     # 같은 평가자 재평가 = 회차 추가 (덮지 않음) · 최신 회차로 점수
        rec = dg.record_review("kit", s, "c1", "chatgpt", FULL, RUBRIC)
        assert rec["round"] == 2
    assert dg.score_product("kit", "c1", RUBRIC, 2)["status"] == "PASS"
    assert len(dg._jsonl(dg._pdir("kit") / "reviews.jsonl")) == 6


def test_fingerprint_mismatch_partial(dg, tmp_path):
    sids = _setup(dg, tmp_path, n=1)
    for by in ("claude", "chatgpt"):
        dg.record_review("kit", sids[0], "c1", by, FULL, RUBRIC)
    dg.record_capture("kit", sids[0], _png(tmp_path, "new.png", (200, 0, 0)), "c1")   # 같은 커밋 재캡처 (다른 지문)
    r = dg.score_product("kit", "c1", RUBRIC, 2)
    assert r["status"] == "PARTIAL" and r["fingerprint_mismatch"] == sids


def test_no_capture_unmeasured_exit3(dg, tmp_path):
    dg.add_screen("kit", "route", "/a")
    assert dg.score_product("kit", "c9", RUBRIC, 2)["status"] == "UNMEASURED"
    assert dg.main(["score", "kit", "--sha", "c9"]) == 3


def test_trigger_states(dg):
    assert dg.trigger_state(None, None)["state"] == "UNKNOWN"
    assert dg.trigger_state(None, None, runnable=True)["state"] == "EARLY_OK"
    assert dg.trigger_state(5, 10, pct=50)["state"] == "REVIEW_DUE"
    assert dg.trigger_state(2, 10, pct=50)["state"] == "NOT_YET"
    assert dg.main(["trigger", "kit"]) == 0


def test_rubric_sum_must_be_100(dg, tmp_path, monkeypatch):
    assert dg.rubric_errors(RUBRIC) == []
    assert dg.rubric_errors(dict(RUBRIC, typography=11))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"design_review": {"rubric": dict(RUBRIC, typography=11), "min_reviewers": 2}}), encoding="utf-8")
    monkeypatch.setenv("DESIGN_REVIEW_MANIFEST", str(bad))
    assert dg.main(["score", "kit", "--sha", "c1"]) == 3
    monkeypatch.setenv("DESIGN_REVIEW_MANIFEST", str(tmp_path / "none.json"))
    assert dg.main(["score", "kit", "--sha", "c1"]) == 3            # 기준 없음 = 미측정


def test_review_scores_validated(dg, tmp_path):
    sids = _setup(dg, tmp_path, n=1)
    with pytest.raises(ValueError):
        dg.record_review("kit", sids[0], "c1", "claude", {"vibes": 3}, RUBRIC)
    with pytest.raises(ValueError):
        dg.record_review("kit", sids[0], "c1", "claude", {"typography": 11}, RUBRIC)
    with pytest.raises(ValueError):
        dg.record_review("kit", sids[0], "c2", "claude", FULL, RUBRIC)      # 그 커밋 캡처 없음


def test_cli_end_to_end(tmp_path, monkeypatch, dg):
    env = dict(os.environ)
    run = lambda *a: subprocess.run([sys.executable, "-B", "-X", "utf8", str(DG), *a], capture_output=True, text=True,  # noqa: E731
                                    encoding="utf-8", errors="replace", env=env)
    assert run("screens-add", "kit", "--kind", "route", "--path", "/home").returncode == 0
    png = _png(tmp_path, "h.png", (9, 9, 9))
    assert run("capture-record", "kit", "kit:route:home", png, "--sha", "c1", "--masked").returncode == 0
    r = run("review-pack", "kit", "--sha", "c1")
    assert r.returncode == 0 and json.loads(r.stdout)["missing"] == []
    assert run("score", "kit", "--sha", "c1").returncode == 1                     # PARTIAL (평가 없음)
    assert run("score", "kit", "--sha", "zz").returncode == 3                     # 캡처 0 = 미측정


def test_missing_rubric_items_not_zero(dg, tmp_path):
    """12-24 검토 A 8: 일부 항목만 준 평가가 기록돼 빠진 항목이 0점으로 합산(→ FAIL)되던 것 · 빠진 항목 = 미측정."""
    sids = _setup(dg, tmp_path, n=1)
    part = {k: v for k, v in FULL.items() if k != "accessibility"}
    with pytest.raises(ValueError):
        dg.record_review("kit", sids[0], "c1", "claude", part, RUBRIC)
    # 검사 이전에 남은 옛 기록(항목 누락)은 점수에 넣지 않는다 → 평가자 수 미달 = PARTIAL (FAIL 아님)
    dg.record_review("kit", sids[0], "c1", "chatgpt", FULL, RUBRIC)
    cap = dg._captures_for("kit", "c1")[sids[0]]
    dg._append(dg._pdir("kit") / "reviews.jsonl", {"ts": "x", "screen_id": sids[0], "commit_sha": "c1", "by": "old",
                                                   "round": 1, "scores": part, "png_sha256": cap["png_sha256"]})
    r = dg.score_product("kit", "c1", RUBRIC, 2)
    assert r["status"] == "PARTIAL" and r["unverified"] == sids


# ── R800 (12-31 검토): 표시(--masked)가 아니라 그림을 보고 저장을 막는가 ──
def _text_png(tmp_path, name, *lines):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (640, 60 * len(lines) + 40), "white")
    d = ImageDraw.Draw(im)
    for i, t in enumerate(lines):
        d.text((20, 20 + 60 * i), t, fill="black", font=ImageFont.load_default(size=28))
    im.save(tmp_path / name)
    return str(tmp_path / name)


def _has_ocr(tmp_path):
    check = getattr(_load(), "_personal_in_image", None)          # 이전 판에는 없음 → 시험을 그대로 돌려 실패를 본다
    return check is None or check(_text_png(tmp_path, "probe.png", "order 1234")) != "unknown"


@pytest.fixture
def ocr(tmp_path):
    if not _has_ocr(tmp_path):
        pytest.skip("Tesseract 없음")


@pytest.mark.parametrize("line", ["Tel 010-1234-5678", "ID 900101-1234567", "Card 4111-1111-1111-1111"])
@pytest.mark.parametrize("masked", [False, True])
def test_personal_number_in_picture_is_not_stored(dg, tmp_path, ocr, line, masked):
    sid = dg.add_screen("kit", "route", "/orders")["id"]
    with pytest.raises(ValueError) as e:
        dg.record_capture("kit", sid, _text_png(tmp_path, "p.png", "Order list", line), "c1", masked=masked)
    assert line.split()[1] not in str(e.value)
    assert not list((tmp_path / "png").rglob("*.png")) and not list((tmp_path / "evidence").rglob("captures.jsonl"))


def test_ordinary_numbers_are_stored_as_checked(dg, tmp_path, ocr):
    sid = dg.add_screen("kit", "route", "/orders")["id"]
    r = dg.record_capture("kit", sid, _text_png(tmp_path, "p.png", "Total 1,230,000", "2026-12-31 14:20", "run 20261231142000"), "c1", masked=True)
    assert r["recorded"] and r["record"]["personal_check"] == "none"
    assert dg.build_pack("kit", "c1")["personal_unchecked"] == []


def test_without_ocr_the_check_is_unknown_not_clean(dg, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_TESSERACT", str(tmp_path / "no-such.exe"))
    sid = dg.add_screen("kit", "route", "/orders")["id"]
    r = dg.record_capture("kit", sid, _text_png(tmp_path, "p.png", "Tel 010-1234-5678"), "c1", masked=True)
    assert r["record"]["personal_check"] == "unknown" and dg.build_pack("kit", "c1")["personal_unchecked"] == [sid]


def test_baseline_picture_with_personal_number_is_refused(dg, tmp_path, ocr, monkeypatch):
    monkeypatch.setattr(dg, "BASE", tmp_path / "base")
    monkeypatch.setattr(dg, "_log", lambda *a: None)
    assert dg.cmd_image_baseline("orders", _text_png(tmp_path, "p.png", "Tel 010-1234-5678")) == 3
    assert not (tmp_path / "base").exists()
