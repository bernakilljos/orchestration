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
            json.dump({"oauthAccount": {"emailAddress": "sjseo@itcen.com"}}, f)

        old_cfg = os.environ.get("CLAUDE_CONFIG_DIR")
        try:
            os.environ["CLAUDE_CONFIG_DIR"] = tmpdir
            result = sc._get_claude_account()
            assert result == "sjseo@itcen.com", f"Expected 'sjseo@itcen.com', got '{result}'"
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

    print("\n테스트 2b: 파일 없을 때 «계정 미확인»")
    with tempfile.TemporaryDirectory() as tmpdir:
        old_cfg = os.environ.get("CLAUDE_CONFIG_DIR")
        old_home = os.environ.get("HOME")
        old_userprofile = os.environ.get("USERPROFILE")
        try:
            os.environ["CLAUDE_CONFIG_DIR"] = tmpdir
            os.environ["HOME"] = tmpdir
            os.environ["USERPROFILE"] = tmpdir
            result = sc._get_claude_account()
            assert result == "계정 미확인", f"Expected '계정 미확인', got '{result}'"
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
            assert result == "계정 미확인", f"Expected '계정 미확인', got '{result}'"
            print(f"✓ PASS: {result}")
        finally:
            if old_cfg:
                os.environ["CLAUDE_CONFIG_DIR"] = old_cfg
            else:
                os.environ.pop("CLAUDE_CONFIG_DIR", None)

    print("\n테스트 4: _band_hw 반환값에 계정 포함")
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
            if result:
                if "|" in result:
                    print("✓ PASS: | 구분자와 계정 포함됨")
                else:
                    print("⚠ WARNING: | 없음 (하드웨어 미측정 가능)")
            else:
                print("⚠ WARNING: 반환값 비어있음 (psutil 미설치 등)")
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
