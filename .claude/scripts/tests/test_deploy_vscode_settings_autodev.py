"""R375 91차 AUTO_DEV — deploy-vscode-settings 격리 시험 (가짜 HOME/APPDATA · 실제 VS Code 설정 미접촉).
1 다른 PC 첫 실행: 옛 .vscode(limit 8 · 소유 기록 없음) → 소유 불명이라 보존(R375 리뷰 21:09) · 소유 기록 값 그대로면 제거 ·
  사용자 설정은 없는 키만 채우고 기존 사용자 값(limit 5)은 덮지 않고 보류 알림
2 그 PC 에서 바꾼 값 보존 (기록 있음 · 사용자 설정 값 직접 변경)
3 템플릿 값 변경 → 지난 템플릿 값 그대로인 키만 갱신
4 멱등 (두 번째 실행 무출력)
5 VS Code 없는 PC = 사용자 설정 만들지 않음
6 주석 있는 사용자 설정 = 건드리지 않음"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402


def test_deploy_vscode_settings_autodev(tmp_path):
    proj, appdata = tmp_path / "proj", tmp_path / "appdata"
    (proj / ".claude" / "hooks").mkdir(parents=True)
    (proj / "setup" / "templates").mkdir(parents=True)
    (proj / ".vscode").mkdir()
    hook = proj / ".claude" / "hooks" / "deploy-vscode-settings.sh"
    shutil.copy(ROOT / "plugins" / "exec_orch" / "hooks" / "deploy-vscode-settings.sh", hook)
    tpl = proj / "setup" / "templates"
    wt, ut = tpl / "vscode-settings.template.json", tpl / "vscode-user-autodev.template.json"
    ws, us = proj / ".vscode" / "settings.json", appdata / "Code" / "User" / "settings.json"
    home = tmp_path / "home"
    env = {**os.environ, "APPDATA": str(appdata), "HOME": str(home), "USERPROFILE": str(home)}

    def run():
        return subprocess.run([bash_exe(), str(hook)], capture_output=True, text=True, encoding="utf-8", env=env).stdout.strip()

    def j(p):
        return json.loads(p.read_text(encoding="utf-8"))

    wt.write_text(json.dumps({"files.exclude": {"a": True}}), encoding="utf-8")
    ut.write_text(json.dumps({"workbench.editor.limit.value": 1, "python.languageServer": "None"}), encoding="utf-8")
    # 5 VS Code 없는 PC + 1 프로젝트 쪽 옛 값 제거
    ws.write_text(json.dumps({"workbench.editor.limit.value": 8, "files.exclude": {"a": True}, "mine": 1}), encoding="utf-8")
    run()
    assert not us.exists(), "VS Code 없는 PC 에 사용자 설정 생성"
    assert j(ws)["workbench.editor.limit.value"] == 8 and j(ws)["mine"] == 1, "소유 기록 없는 프로젝트 값을 지움"
    rec_ws = proj / ".claude" / "state" / "vscode-template-applied.json"
    rec_ws.write_text(json.dumps({"files.exclude": {"a": True}, "workbench.editor.limit.value": 8}), encoding="utf-8")
    run()
    assert "workbench.editor.limit.value" not in j(ws) and j(ws)["mine"] == 1, "소유 기록 값 그대로인 키를 안 지움"
    # 1 VS Code 있는 PC 첫 실행 (기록 없음 · 사용자가 이미 limit 5)
    us.parent.mkdir(parents=True)
    us.write_text(json.dumps({"editor.fontSize": 14, "workbench.editor.limit.value": 5}), encoding="utf-8")
    out = run()
    assert j(us) == {"editor.fontSize": 14, "workbench.editor.limit.value": 5, "python.languageServer": "None"}, j(us)
    assert "보류 1개" in out and "workbench.editor.limit.value" in out, out
    assert run() == "", "보류 알림이 매번 반복"
    u = j(us)
    u["workbench.editor.limit.value"] = 1          # 사용자가 템플릿 값으로 맞추면 다음부터 관리 소유
    us.write_text(json.dumps(u), encoding="utf-8")
    run()
    # 2 그 PC 에서 바꾼 값 보존
    u = j(us)
    u["python.languageServer"] = "Pylance"
    us.write_text(json.dumps(u), encoding="utf-8")
    out = run()
    assert "보류 1개" in out and j(us)["python.languageServer"] == "Pylance"
    # 3 템플릿 변경 → 지난 값 그대로인 키만 갱신
    ut.write_text(json.dumps({"workbench.editor.limit.value": 2, "python.languageServer": "Jedi"}), encoding="utf-8")
    run()
    assert j(us)["workbench.editor.limit.value"] == 2 and j(us)["python.languageServer"] == "Pylance", j(us)
    # 4 멱등
    assert run() == ""
    # 6 주석 있는 사용자 설정
    us.write_text('{\n  // 주석\n  "x": 1\n}', encoding="utf-8")
    out = run()
    assert us.read_text(encoding="utf-8").startswith("{\n  // 주석") and "해석 불가" in out


def test_non_dict_ownership_record_is_treated_as_none(tmp_path):
    """R375 리뷰 22:07: JSON 으로는 유효하지만 사전이 아닌 소유 기록(null·목록·문자열) = 기록 없음 — 문자열 기록이면
    «k in rec» 가 부분 문자열로 참이 되어 사용자 값을 덮을 수 있었다."""
    proj, appdata = tmp_path / "proj", tmp_path / "appdata"
    (proj / ".claude" / "hooks").mkdir(parents=True)
    (proj / "setup" / "templates").mkdir(parents=True)
    hook = proj / ".claude" / "hooks" / "deploy-vscode-settings.sh"
    shutil.copy(ROOT / "plugins" / "exec_orch" / "hooks" / "deploy-vscode-settings.sh", hook)
    (proj / "setup" / "templates" / "vscode-user-autodev.template.json").write_text(json.dumps({"a.b": 1}), encoding="utf-8")
    us = appdata / "Code" / "User" / "settings.json"
    us.parent.mkdir(parents=True)
    env = {**os.environ, "APPDATA": str(appdata), "HOME": str(tmp_path / "h"), "USERPROFILE": str(tmp_path / "h")}
    for bad in ("null", "[\"a.b\"]", "\"a.b\""):
        us.write_text(json.dumps({"a.b": 5}), encoding="utf-8")
        (us.parent / ".orch-autodev-applied.json").write_text(bad, encoding="utf-8")
        subprocess.run([bash_exe(), str(hook)], capture_output=True, env=env)
        assert json.loads(us.read_text(encoding="utf-8"))["a.b"] == 5, bad
