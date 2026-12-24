#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""하드웨어 띠에 로그인 계정 추가 — 테스트"""
import json
import os
import sys
import tempfile
import importlib.util

def test_all():
    # statusline_context.py 로드
    spec = importlib.util.spec_from_file_location(
        "statusline_context",
        os.path.join(os.path.dirname(__file__), "..", "statusline_context.py")
    )
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)

    print("=" * 60)
    print("테스트 1: 임시 설정 파일에서 계정 읽기")
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_file = os.path.join(tmpdir, ".claude.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"oauthAccount": {"emailAddress": "user-work@example.com"}}, f)

        old_cfg = os.environ.get("CLAUDE_CONFIG_DIR")
        try:
            os.environ["CLAUDE_CONFIG_DIR"] = tmpdir
            result = sc._get_claude_account()
            assert result == "user-work@example.com", f"Expected 'user-work@example.com', got '{result}'"
            print(f"✓ PASS: {result}")
        finally:
            if old_cfg:
                os.environ["CLAUDE_CONFIG_DIR"] = old_cfg
            else:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)

    print("\n테스트 2: 기본 경로 (홈/.claude.json) · CLAUDE_CONFIG_DIR 없이")
    with tempfile.TemporaryDirectory() as tmphome:
        cfg_file = os.path.join(tmphome, ".claude.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"oauthAccount": {"emailAddress": "home@example.com"}}, f)

        old_home = os.environ.get("HOME")
        old_userprofile = os.environ.get("USERPROFILE")
        old_cfg = os.environ.get("CLAUDE_CONFIG_DIR")
        try:
            os.environ["HOME"] = tmphome
            os.environ["USERPROFILE"] = tmphome
            if old_cfg:
                os.environ.pop("CLAUDE_CONFIG_DIR")
            result = sc._get_claude_account()
            assert result == "home@example.com", f"Expected 'home@example.com', got '{result}'"
            print(f"✓ PASS: {result}")
        finally:
            if old_home:
                os.environ["HOME"] = old_home
            else:
                os.environ.pop("HOME", None)
            if old_userprofile:
                os.environ["USERPROFILE"] = old_userprofile
            else:
                os.environ.pop("USERPROFILE", None)
            if old_cfg:
                os.environ["CLAUDE_CONFIG_DIR"] = old_cfg

    print("\n테스트 2b: 파일 없을 때 «미확인»")
    with tempfile.TemporaryDirectory() as tmpdir:
        old_cfg = os.environ.get("CLAUDE_CONFIG_DIR")
        old_home = os.environ.get("HOME")
        old_userprofile = os.environ.get("USERPROFILE")
        try:
            os.environ["CLAUDE_CONFIG_DIR"] = tmpdir
            os.environ["HOME"] = tmpdir
            os.environ["USERPROFILE"] = tmpdir
            result = sc._get_claude_account()
            assert result == "미확인", f"Expected '미확인', got '{result}'"
            print(f"✓ PASS: {result}")
        finally:
            if old_cfg:
                os.environ["CLAUDE_CONFIG_DIR"] = old_cfg
            else:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)
            if old_home:
                os.environ["HOME"] = old_home
            else:
                os.environ.pop("HOME", None)
            if old_userprofile:
                os.environ["USERPROFILE"] = old_userprofile
            else:
                os.environ.pop("USERPROFILE", None)

    print("\n테스트 3: oauthAccount 없을 때")
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_file = os.path.join(tmpdir, ".claude.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"someKey": "value"}, f)

        old_cfg = os.environ.get("CLAUDE_CONFIG_DIR")
        try:
            os.environ["CLAUDE_CONFIG_DIR"] = tmpdir
            result = sc._get_claude_account()
            assert result == "미확인", f"Expected '미확인', got '{result}'"
            print(f"✓ PASS: {result}")
        finally:
            if old_cfg:
                os.environ["CLAUDE_CONFIG_DIR"] = old_cfg
            else:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)

    print("\n테스트 4: _band_hw 하드웨어 줄에는 계정이 없다 (12-11 사용자 지시 · 비용 줄 «계정(…)» 로 이동)")
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_file = os.path.join(tmpdir, ".claude.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"oauthAccount": {"emailAddress": "user@example.com"}}, f)

        old_cfg = os.environ.get("CLAUDE_CONFIG_DIR")
        try:
            os.environ["CLAUDE_CONFIG_DIR"] = tmpdir
            cwd = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            result = sc._band_hw(cwd)
            print(f"반환값 샘플: {result[:150] if len(result) > 150 else result}")
            assert "user@example.com" not in result and " | " not in result, result   # 12-11: 계정은 비용 줄로 옮김
        finally:
            if old_cfg:
                os.environ["CLAUDE_CONFIG_DIR"] = old_cfg
            else:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)

    print("\n✅ 모든 테스트 완료")

if __name__ == "__main__":
    try:
        test_all()
    except AssertionError as e:
        print(f"\n❌ 테스트 실패: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ 오류: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


def test_fast_badge_full_tokens_is_just_clear(tmp_path):
    """12-11 사용자 지시: 토큰이 차면 띠 fast 칸은 간단히 «[!] /clear» 만 (권장·임박·compact 설명 X · 자동 compact 가 알아서)."""
    import re
    spec = importlib.util.spec_from_file_location("sl_fast", os.path.join(os.path.dirname(__file__), "..", "statusline_context.py"))
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for pct in (85, 97):
        g = sc.extra_gauges(root, {"_ctx_pct": pct, "rate_limits": {"seven_day": {"used_percentage": 10}, "five_hour": {"used_percentage": 10}}})
        fast = re.sub(r"\[[0-9;]*m", "", g.get("fast") or "")
        assert fast == "[!] /clear", (pct, fast)


def test_cost_line_order_account_first_no_estimate_word():
    """12-11 사용자 지시: 비용 줄 = 계정(…) · 세션 · N월 · 연간 · 환율(1,350) · «추정»·«기본» 글자 없음 (12-11 한 번 다른 판으로 덮여 빠졌던 것 재발 방지)."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "statusline_context.py"), encoding="utf-8").read()
    i = src.index('f"계정({_get_claude_account()}) · "')
    block = src[i:i + 400]
    assert block.index("세션 $") < block.index("월 $") < block.index("연간 $") < block.index("환율({rate")
    assert "추정" not in block and "기본" not in block and "환율 1350 기본" not in src
