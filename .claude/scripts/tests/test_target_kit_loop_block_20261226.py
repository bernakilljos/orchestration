"""R1149 항목 6 — 전파 대상에서는 키트 점검 주기 반복(결함 전수 점검·설계 검증·협업 점검)을 예약 발동 때 막는다.

키트 저장소·사람이 직접 넣은 프롬프트·제품 작업 예약은 그대로 둔다. 판정 실패는 막지 않는다 (fail-open).
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))

import target_scope  # noqa: E402
from paths import KIT_MANIFEST_REL  # noqa: E402

KIT_PROMPT = "[LOOP] [10분 주기 결함 전수 점검] 영역 0 디스크 점검"
PRODUCT_PROMPT = "[LOOP] 주문 API 응답 시간 측정 후 느린 쿼리 개선"


def _target(tmp_path: Path) -> Path:
    t = tmp_path / "proj"
    m = t.joinpath(*KIT_MANIFEST_REL) if isinstance(KIT_MANIFEST_REL, tuple) else t / KIT_MANIFEST_REL
    m.parent.mkdir(parents=True, exist_ok=True)
    m.write_text(json.dumps({"files": {}}), encoding="utf-8")
    return t


def test_block_in_target_for_kit_loop(tmp_path):
    why = target_scope.kit_loop_block(KIT_PROMPT, _target(tmp_path))
    assert "키트 저장소의 일" in why


def test_kit_repo_not_blocked():
    assert target_scope.kit_loop_block(KIT_PROMPT, ROOT) == ""


def test_product_loop_not_blocked(tmp_path):
    assert target_scope.kit_loop_block(PRODUCT_PROMPT, _target(tmp_path)) == ""


def test_judge_failure_fails_open(monkeypatch, tmp_path):
    def boom(_root=None):
        raise RuntimeError("x")
    monkeypatch.setattr(target_scope, "is_target", boom)
    assert target_scope.kit_loop_block(KIT_PROMPT, _target(tmp_path)) == ""


def _dispatch(root: Path, prompt: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root))
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    payload = {"prompt": prompt, "session_id": "t-kitloop", "transcript_path": str(root / "none.jsonl"),
               "hook_event_name": "UserPromptSubmit"}
    return subprocess.run([sys.executable, "-X", "utf8", str(root / ".claude" / "hooks" / "prompt-dispatch.py")],
                          input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), cwd=str(root), env=env,
                          capture_output=True, timeout=60)


def test_prompt_dispatch_blocks_scheduled_kit_loop_in_target(tmp_path):
    t = _target(tmp_path)
    shutil.copytree(ROOT / ".claude" / "hooks", t / ".claude" / "hooks",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / ".claude" / "scripts" / "lib", t / ".claude" / "scripts" / "lib",
                    ignore=shutil.ignore_patterns("__pycache__"))
    r = _dispatch(t, KIT_PROMPT)
    out = json.loads(r.stdout.decode("utf-8") or "{}")
    assert out.get("decision") == "block", r.stdout.decode("utf-8", "replace")[:500] + r.stderr.decode("utf-8", "replace")[-500:]
    # 사람이 직접 넣은 같은 내용(예약 표지 없음)은 막지 않는다
    r2 = _dispatch(t, KIT_PROMPT.replace("[LOOP] ", ""))
    out2 = json.loads(r2.stdout.decode("utf-8") or "{}")
    assert out2.get("decision") != "block"


def test_auto_planner_direction_block_only_in_kit(tmp_path):
    """R1149 항목 4: 키트의 «대상 확정 4갈래» 블록은 키트에서만 · 대상에는 한 줄 · 둘 다 JSON 으로 해석된다."""
    sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "hooks")]
    import importlib.util
    spec = importlib.util.spec_from_file_location("upap_dir", ROOT / ".claude" / "hooks" / "prompt" / "user_prompt_auto_planner.py")
    u = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(u)

    def ctx_of(tpl):
        s = tpl.replace("${PROJECT_ROOT}", "x")
        for k in ("${GUIDE}", "${SUBAGENT_GUIDE}", "${MEMORY_GUIDE}", "${ALARM_GUIDE}", "${COMPACT_GUIDE}"):
            s = s.replace(k, "")
        return json.loads(s)["hookSpecificOutput"]["additionalContext"]

    kit = ctx_of(u._template_for(ROOT))
    tgt = ctx_of(u._template_for(_target(tmp_path)))
    assert "[대상 확정 REQUIRED" in kit
    assert "[대상 확정 REQUIRED" not in tgt and tgt.startswith("[대상] 이 저장소는 키트를 전파받은 프로젝트")
    assert "[auto-planner ENFORCED]" in tgt


@pytest.mark.parametrize("prompt", ["[10분 주기 R375 협업 점검] git fetch 후 .ai-collab/reviews 확인",
                                    "30분 자동 점검: 협업 대기 루프 확인 · 새 판정이면 전파",
                                    "[주기] 결함 전수점검 — 키트 기준 영역 0",
                                    "설계검증 7항목 — 하위 에이전트로 실행",
                                    "auto-save-next-actions manual-add 로 기록"])
def test_kit_loop_variants_blocked_in_target(tmp_path, prompt):
    """33차 #9: 띄어쓰기 변형·실제 30분 점검 문구도 막는다."""
    assert target_scope.kit_loop_block(prompt, _target(tmp_path)) != ""


@pytest.mark.parametrize("prompt", ["[주기 점검] 제품 협업 점검 화면 회귀", "매일 설계 검증 문서 초안 갱신"])
def test_product_loop_with_check_words_not_blocked(tmp_path, prompt):
    """33차 #10: 제품 작업 예약에 «협업 점검»·«설계 검증» 낱말만 있으면 막지 않는다 (인프라 낱말 없음)."""
    assert target_scope.kit_loop_block(prompt, _target(tmp_path)) == ""
