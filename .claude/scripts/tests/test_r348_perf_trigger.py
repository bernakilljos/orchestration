"""R354 13차 큐 중 발견: 성능 게이트 «상태줄 1회» 트리거가 lib/*.py 전체라, 상태줄이 불러오지도 않는 모듈
(independent_verifier.py · R348#1) 을 바꿔도 측정·차단됐다 (같은 조건 교대 측정 HEAD 568ms · 변경 666ms 범위 겹침 ·
-X importtime 에 independent_verifier 없음). 트리거 = 상태줄이 실제로 여는 저장소 파일 + 상태줄 자신.
반대 방향(상태줄이 새 모듈을 불러오는데 트리거에 없음)을 이 시험이 실제 실행으로 막는다."""
import fnmatch
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROBE = Path(__file__).resolve().parent / "fixtures" / "statusline_open_probe.py"


def _item(name):
    cfg = json.loads((ROOT / ".claude" / "config" / "perf-budget.json").read_text(encoding="utf-8"))
    return next(i for i in cfg["items"] if i["name"] == name)


def _loaded():
    r = subprocess.run([sys.executable, "-X", "utf8", str(PROBE), str(ROOT)], capture_output=True, text=True,
                       encoding="utf-8", timeout=120, cwd=str(ROOT))
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_statusline_trigger_covers_every_loaded_repo_module():
    loaded = _loaded()
    # trace.py 는 추적·원장 상태가 있을 때만 열린다 (CI 러너엔 없음 · a2d5cb83 Windows 필수 잡 실패 원인) → 상태줄 자신만 필수
    assert ".claude/scripts/statusline_context.py" in loaded, loaded
    trig = _item("상태줄 1회")["triggers"]
    missing = [p for p in loaded if not any(fnmatch.fnmatch(p, g) for g in trig)]
    assert not missing, f"상태줄이 여는데 성능 트리거에 없는 파일: {missing}"


def test_statusline_trigger_not_whole_lib():
    trig = _item("상태줄 1회")["triggers"]
    assert ".claude/scripts/lib/*.py" not in trig
    assert not any(fnmatch.fnmatch(".claude/scripts/lib/independent_verifier.py", g) for g in trig)


def test_statusline_wrapper_sourced_files_in_trigger():
    """12-26 설계 검증 12차 F6: 측정 명령은 statusline-wrapper.sh 인데 탐침은 statusline_context 만 봐서,
    wrapper 가 source 하는 .claude/hooks/find-python.sh(python-path.txt 없는 격리 사본에서 실행됨)가 트리거에서 빠졌다."""
    import re
    w = (ROOT / ".claude" / "scripts" / "statusline-wrapper.sh").read_text(encoding="utf-8")
    sourced = sorted({".claude/hooks/" + m for m in re.findall(r"(?:source|\.)\s+\S*?hooks/([\w.-]+\.sh)", w)})
    trig = _item("상태줄 1회")["triggers"]
    missing = [p for p in sourced if not any(fnmatch.fnmatch(p, g) for g in trig)]
    assert not missing, f"wrapper 가 source 하는데 트리거에 없음: {missing}"


def test_statusline_child_scripts_in_trigger():
    """13차 결함 6: 상태줄이 캐시가 없을 때 자식으로 실행하는 .claude/scripts/*.py(standing-requirements·drift-detect·health-check)가
    트리거에 없어 그 스크립트가 느려져도 성능 게이트가 재지 않았다."""
    import re
    src = (ROOT / ".claude" / "scripts" / "statusline_context.py").read_text(encoding="utf-8")
    run = sorted({".claude/scripts/" + m for m in re.findall(r'"\.claude",\s*"scripts",\s*"([\w.-]+\.py)"', src)})
    # 측정 시간에 들어가지 않는 것만 제외 (이유가 바뀌면 이 목록도 바꾼다):
    #   common-metrics.py = 분리 실행(Popen · 기다리지 않음) · golden-test.py = 있는지만 봄(실행 안 함)
    not_timed = {".claude/scripts/common-metrics.py", ".claude/scripts/golden-test.py"}
    assert "_sp.Popen([sys.executable, \"-X\", \"utf8\", scr, \"--if-stale\"]" in src, "common-metrics 분리 실행 꼴이 바뀜 — 제외 목록 재검토"
    run = [p for p in run if p not in not_timed]
    assert run, "자식 스크립트를 하나도 못 찾음 (탐지 꼴이 바뀜)"
    trig = _item("상태줄 1회")["triggers"]
    missing = [p for p in run if not any(fnmatch.fnmatch(p, g) for g in trig)]
    assert not missing, f"상태줄이 실행하는데 트리거에 없음: {missing}"


def test_statusline_child_opened_files_in_trigger():
    """14차 결함 7: 측정 시간 안의 동기 자식(standing-requirements stats 등)이 여는 저장소 파일이 트리거에 없었다
    (캐시를 비운 사본에서 감사 훅으로 실측: seed.json·approval-gate.py·merge-to-target.py·settings.json · repair_sandbox 가 sandbox-policy.json).
    이 탐침은 자식 프로세스를 따라가지 못해(in-process 만) 실측 목록을 고정해 둔다 — 자식이 여는 파일이 바뀌면 이 목록도 다시 잰다."""
    need = [".claude/scripts/standing-requirements.seed.json", ".claude/scripts/approval-gate.py", ".claude/scripts/merge-to-target.py",
            ".claude/settings.json", ".claude/config/sandbox-policy.json"]
    for p in need:
        assert (ROOT / p).exists(), f"실측 목록의 파일이 없어짐 — 다시 잰다: {p}"
    trig = _item("상태줄 1회")["triggers"]
    missing = [p for p in need if not any(fnmatch.fnmatch(p, g) for g in trig)]
    assert not missing, f"상태줄 자식이 여는데 트리거에 없음: {missing}"



def test_statusline_drift_and_seed_targets_in_trigger():
    """15차 결함 12·13: 고정 목록 시험은 drift-detect status(측정 중 동기 자식)가 해시하는 rules·hooks·agents·CLAUDE.md 와
    seed verify_target·분리 실행 .sh 를 못 잡았다 → 정본(drift-detect 의 glob·CORE_FILES · seed · statusline_context 의 .sh)에서 동적으로 뽑아 대조."""
    import ast
    import re as _re
    trig = _item("상태줄 1회")["triggers"]
    tree = ast.parse((ROOT / ".claude/scripts/drift-detect.py").read_text(encoding="utf-8"))
    consts = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            try:
                consts[n.targets[0].id] = ast.literal_eval(n.value)
            except Exception:
                pass
    globs = [consts[k] for k in ("RULE_GLOB", "HOOK_GLOB", "AGENT_GLOB")]
    files = [str(p.relative_to(ROOT)).replace("\\", "/") for g in globs for p in sorted(ROOT.glob(g))]
    files += [f for f in consts["CORE_FILES"] if (ROOT / f).exists()]
    seed = json.loads((ROOT / ".claude/scripts/standing-requirements.seed.json").read_text(encoding="utf-8"))
    files += sorted({v for v in _re.findall(r'"verify_target":\s*"([^"]+)"', json.dumps(seed, ensure_ascii=False))
                     if (ROOT / v).is_file()})
    files += [".claude/scripts/" + f for f in sorted(set(_re.findall(r'"(refresh-[\w-]+\.sh)"',
                                                                    (ROOT / ".claude/scripts/statusline_context.py").read_text(encoding="utf-8"))))]
    assert len(files) > 50, files[:5]
    missing = [f for f in files if not any(fnmatch.fnmatch(f, g) for g in trig)]
    assert not missing, f"상태줄 측정 중 읽거나 실행하는데 트리거에 없음: {missing[:20]}"
