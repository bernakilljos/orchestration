#!/usr/bin/env python
"""
Test STD-KOREAN-001: False positive fix for mid-turn narration.

Issue: korean_report_drift.py 과 standing-requirements.py cmd_lang_check() 가
도구 실행 직후 중간 진행 보고(영어 narration)를 최종 사용자 보고로 오탐.

Expected behavior:
- (a) 영어 narration + tool_use + 한글 최종 보고 → NO warning
- (b) 영어만의 최종 메시지(tool_use 없음) → warning
- (c) 코드/식별자 많은 한글 보고 → warning 없음
"""
import json
import os
import sys
import tempfile
from pathlib import Path

# Add script dir to path
script_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(script_dir))

# Import from the scripts directory
import importlib.util
spec = importlib.util.spec_from_file_location("standing_requirements", script_dir / "standing-requirements.py")
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)


def create_fixture_transcript(fixture_type: str) -> str:
    """Create a synthetic transcript JSONL fixture."""
    fixtures = {
        "case_a_english_narration_then_korean_report": [
            # User input
            {
                "type": "user",
                "uuid": "user-1",
                "message": {
                    "content": [{"type": "text", "text": "커밋해줘"}]
                }
            },
            # Assistant: English narration BEFORE tool_use, then tool_use, then Korean final report
            {
                "type": "assistant",
                "uuid": "asst-1",
                "message": {
                    "content": [
                        {"type": "text", "text": "Now commit on top of origin via worktree (gate in progress stays valid) and push."},
                        {"type": "tool_use", "id": "bash-1", "name": "bash", "input": {"command": "git add -A && git commit -m 'test'"}},
                    ]
                }
            },
            # Tool result
            {
                "type": "user",
                "message": {
                    "content": [
                        {"type": "tool_result", "tool_use_id": "bash-1", "content": "[main abc123] test\n2 files changed"}
                    ]
                }
            },
            # Assistant: Final Korean report (after tool_use)
            {
                "type": "assistant",
                "uuid": "asst-2",
                "message": {
                    "content": [
                        {"type": "text", "text": "커밋이 완료되었습니다. 2개 파일이 변경되었고 원격에 푸시됩니다."}
                    ]
                }
            }
        ],

        "case_b_english_only_final_message": [
            # User input
            {
                "type": "user",
                "uuid": "user-2",
                "message": {
                    "content": [{"type": "text", "text": "What is the status of the deployment process?"}]
                }
            },
            # Assistant: Final message ENTIRELY in English with NO tool_use
            {
                "type": "assistant",
                "uuid": "asst-3",
                "message": {
                    "content": [
                        {"type": "text", "text": "The build completed successfully with no errors detected in the entire deployment pipeline at this stage. Everything appears to be working as expected."}
                    ]
                }
            }
        ],

        "case_c_korean_with_code_identifiers": [
            # User input
            {
                "type": "user",
                "uuid": "user-3",
                "message": {
                    "content": [{"type": "text", "text": "함수 고쳐줘"}]
                }
            },
            # Assistant: Korean with code/identifiers
            {
                "type": "assistant",
                "uuid": "asst-4",
                "message": {
                    "content": [
                        {"type": "text", "text": "`_hangul_ratio()` 함수를 수정했습니다. `LANG_MIN_HANGUL=0.30` 임계값을 적용하고 URL과 경로는 제외합니다. 테스트: `pytest test_korean.py` 실행했으니 확인해보세요."}
                    ]
                }
            }
        ],

        "case_d_english_narration_before_tooluse_no_final_report": [
            # User input
            {
                "type": "user",
                "uuid": "user-4",
                "message": {
                    "content": [{"type": "text", "text": "커밋해줘"}]
                }
            },
            # Assistant: REAL FORMAT - same message.id, separate lines
            # Line 1: English narration (before tool_use)
            {
                "type": "assistant",
                "uuid": "asst-5-part1",
                "message": {
                    "id": "msg_D",
                    "content": [
                        {"type": "text", "text": "Now committing the changes with the proper message format and ensuring all validations pass correctly."}
                    ]
                }
            },
            # Line 2: tool_use block (same message.id)
            {
                "type": "assistant",
                "uuid": "asst-5-part2",
                "message": {
                    "id": "msg_D",
                    "content": [
                        {"type": "tool_use", "id": "bash-2", "name": "bash", "input": {"command": "git commit"}}
                    ]
                }
            }
        ]
    }

    if fixture_type not in fixtures:
        raise ValueError(f"Unknown fixture type: {fixture_type}")

    with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
        for entry in fixtures[fixture_type]:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
        return f.name


def test_case_a_english_narration_before_tool_then_korean_report():
    """
    Should NOT trigger warning.

    This is the false positive case: English narration before tool_use
    should not count as the user-facing report when followed by a Korean final report.
    """
    transcript = create_fixture_transcript("case_a_english_narration_then_korean_report")
    try:
        items = sr._turn_assistant_texts(transcript)

        # Should have 2 assistant messages
        assert len(items) >= 1, "Should extract assistant messages"

        # Check the actual text collected
        # OLD (buggy): includes both narration and final report
        # NEW (fixed): should only check final Korean report or handle it differently

        # For now, verify what's collected
        print(f"Case A - Items collected: {len(items)}")
        for i, item in enumerate(items):
            text = item['text']
            ratio, n = sr._hangul_ratio(text)
            print(f"  Item {i}: len={n} chars, hangul_ratio={ratio:.0%}")
            print(f"    Text preview: {text[:100]}")

        # The issue: if the first message contains the English narration,
        # it will fail the hangul check even though there's a Korean report after.
        # The fix should ensure we either:
        # 1. Skip text blocks before tool_use, OR
        # 2. Only check the final text block after all tool_use, OR
        # 3. Treat messages with tool_use specially

    finally:
        Path(transcript).unlink()


def test_case_b_english_only_final_message():
    """
    Should trigger warning.

    Pure English final message with no tool_use should be flagged.
    """
    transcript = create_fixture_transcript("case_b_english_only_final_message")
    try:
        items = sr._turn_assistant_texts(transcript)
        assert len(items) >= 1

        last_item = items[-1]
        ratio, n = sr._hangul_ratio(last_item['text'])

        print(f"\nCase B - Last message: {n} chars, hangul_ratio={ratio:.0%}")
        print(f"  Should trigger: {n >= sr.LANG_MIN_LETTERS and ratio < sr.LANG_MIN_HANGUL}")

        assert n >= sr.LANG_MIN_LETTERS, "Message should be long enough"
        assert ratio < sr.LANG_MIN_HANGUL, "Should be detected as English"

    finally:
        Path(transcript).unlink()


def test_case_c_korean_with_code_identifiers():
    """
    Should NOT trigger warning.

    Korean report with code/identifiers mixed in should pass.
    """
    transcript = create_fixture_transcript("case_c_korean_with_code_identifiers")
    try:
        items = sr._turn_assistant_texts(transcript)
        assert len(items) >= 1

        last_item = items[-1]
        ratio, n = sr._hangul_ratio(last_item['text'])

        print(f"\nCase C - Korean with code: {n} chars, hangul_ratio={ratio:.0%}")

        # Should have high hangul ratio despite code identifiers
        assert ratio >= sr.LANG_MIN_HANGUL, f"Should pass: {ratio:.0%} >= {sr.LANG_MIN_HANGUL}"

    finally:
        Path(transcript).unlink()


def test_case_d_english_narration_before_tooluse_no_final_report():
    """
    Should NOT trigger warning (after fix).

    THIS IS THE ACTUAL FALSE POSITIVE CASE:
    - English narration + tool_use in SAME message
    - PostToolUse hook runs and checks the message
    - OLD behavior: Extracted all text blocks (narration + tool_use) → flagged as English
    - NEW behavior: Only extracts text AFTER tool_use → no items extracted → no warning
    """
    transcript = create_fixture_transcript("case_d_english_narration_before_tooluse_no_final_report")
    try:
        items = sr._turn_assistant_texts(transcript)

        print(f"\nCase D - English narration + tool_use (NO final report):")
        print(f"  Items extracted: {len(items)}")

        if len(items) == 0:
            print(f"  Result: PASS (no warning - message is tool execution, not a user report)")
        else:
            last_item = items[-1]
            text = last_item['text']
            ratio, n = sr._hangul_ratio(text)
            print(f"  Text extracted: {n} chars, hangul_ratio={ratio:.0%}")
            if n >= sr.LANG_MIN_LETTERS and ratio < sr.LANG_MIN_HANGUL:
                print(f"  Result: FAIL (would trigger warning - fix not working)")
            else:
                print(f"  Result: PASS (hangul ratio OK)")

    finally:
        Path(transcript).unlink()


if __name__ == "__main__":
    print("=" * 70)
    print("Test: STD-KOREAN-001 False Positive Detection")
    print("=" * 70)

    print("\n[TEST 1] Case A: English narration + tool_use + Korean report")
    try:
        test_case_a_english_narration_before_tool_then_korean_report()
        print("  ✓ Executed")
    except AssertionError as e:
        print(f"  ✗ FAILED: {e}")
    except Exception as e:
        print(f"  ✗ ERROR: {e}")

    print("\n[TEST 2] Case B: English-only final message (should warn)")
    try:
        test_case_b_english_only_final_message()
        print("  ✓ PASSED")
    except AssertionError as e:
        print(f"  ✗ FAILED: {e}")
    except Exception as e:
        print(f"  ✗ ERROR: {e}")

    print("\n[TEST 3] Case C: Korean with code identifiers (should pass)")
    try:
        test_case_c_korean_with_code_identifiers()
        print("  ✓ PASSED")
    except AssertionError as e:
        print(f"  ✗ FAILED: {e}")
    except Exception as e:
        print(f"  ✗ ERROR: {e}")

    print("\n[TEST 4] Case D: English narration + tool_use (the FALSE POSITIVE)")
    try:
        test_case_d_english_narration_before_tooluse_no_final_report()
        print("  ✓ Executed")
    except Exception as e:
        print(f"  ✗ ERROR: {e}")

    print("\n" + "=" * 70)
    print("Note: Run after implementing the fix to verify correct behavior")
    print("=" * 70)
