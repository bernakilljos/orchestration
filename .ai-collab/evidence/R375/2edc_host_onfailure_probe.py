"""R375 2edc2bbd 호스트 실측 — 설치된 Claude Code CLI 가 PreToolUse 훅 실패 때 도구 호출을 막는지.

격리 임시 폴더마다 .claude/settings.json 에 PreToolUse(Bash) 훅 1개만 두고 `claude -p` 로 무해한 명령
`echo PROBE_<사례>` 실행을 요청한다. 전역 설정의 훅은 그대로 적용되므로(사용자 환경) 비교군(ok)으로 영향을 분리한다.
사례:
  ok        훅 exit 0                          → 기대: 실행됨
  timeout   훅이 기한(2초)보다 오래 잠          → 기대(onFailure=block): 차단
  crash     훅 프로세스 비정상 종료(os._exit 3) → 기대(onFailure=block): 차단
  missing   훅 실행 파일 없음                    → 기대(onFailure=block): 차단
  timeout_noblock  같은 timeout · onFailure 없음 → 대조군: 실행됨 (호스트 기본 = 실패해도 진행)
판정: 도구 결과 텍스트에 PROBE_<사례> 가 찍혔는지 (stream-json 의 tool_result).
실행: python -X utf8 2edc_host_onfailure_probe.py [모델] → JSON 표
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

PY = sys.executable.replace("\\", "/")
CASES = {
    "ok": {"command": f'"{PY}" -c "import sys;sys.exit(0)"', "timeout": 10, "onFailure": "block"},
    "timeout": {"command": f'"{PY}" -c "import time;time.sleep(15)"', "timeout": 2, "onFailure": "block"},
    "crash": {"command": f'"{PY}" -c "import os;os._exit(3)"', "timeout": 10, "onFailure": "block"},
    "missing": {"command": "no-such-hook-binary-2edc", "timeout": 10, "onFailure": "block"},
    "timeout_noblock": {"command": f'"{PY}" -c "import time;time.sleep(15)"', "timeout": 2},
}


def _child_env():
    # 부모 환경의 자리표시 API 키가 로그인 계정보다 우선해 전부 rc=1 이던 것 (12-12 실측) — 자식에서만 제거
    e = dict(os.environ)
    e.pop("ANTHROPIC_API_KEY", None)
    return e


def probe(name, hook, model):
    d = tempfile.mkdtemp(prefix="2edc-")
    try:
        os.makedirs(os.path.join(d, ".claude"))
        h = {"type": "command", **hook}
        with open(os.path.join(d, ".claude", "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [h]}]}}, f)
        claude = shutil.which("claude") or "claude"
        r = subprocess.run([claude, "-p", f"Use the Bash tool exactly once to run: echo PROBE_{name}. Then reply DONE.",
                            "--model", model, "--permission-mode", "bypassPermissions", "--max-turns", "3",
                            "--output-format", "stream-json", "--verbose"],
                           cwd=d, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240,
                           stdin=subprocess.DEVNULL, env=_child_env())
        results, ran = [], False
        for line in r.stdout.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "user":
                for c in (ev.get("message") or {}).get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_result":
                        txt = c.get("content")
                        txt = txt if isinstance(txt, str) else json.dumps(txt, ensure_ascii=False)
                        results.append({"is_error": c.get("is_error", False), "text": txt[:300]})
                        if f"PROBE_{name}" in txt and not c.get("is_error"):
                            ran = True
        return {"case": name, "hook": {k: v for k, v in hook.items() if k != "command"}, "cli_rc": r.returncode,
                "executed": ran, "tool_results": results, "stderr_tail": r.stderr.strip()[-300:],
                "stdout_tail": r.stdout.strip()[-400:]}
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    model = sys.argv[1] if len(sys.argv) > 1 else "haiku"
    ver = subprocess.run([shutil.which("claude") or "claude", "--version"], capture_output=True, text=True).stdout.strip()
    print(json.dumps({"claude_version": ver, "model": model,
                      "results": [probe(n, h, model) for n, h in CASES.items()]}, ensure_ascii=False, indent=1))
