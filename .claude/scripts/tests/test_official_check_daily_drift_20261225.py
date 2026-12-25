"""R375#3 12-25 실측: 09시 공식 기능 점검 예약이 하루씩 걸러 건너뛰어졌다 (실행 기록 12-18·20·22·24 · 빠짐 19·21·23·25).
원인: check-official-features.sh 는 마지막 점검 표식이 86,400초 안이면 기록 없이 exit 0 — 예약은 매일 09:00:01 에
시작하는데 전날 표식은 09:00:11 이라 나이 86,390초 → 10초 모자라 건너뜀(스케줄러 결과 0 · 로그 없음).
예약 래퍼는 «24h throttle 만료시키지 않고 호출» 이라 적었지만 강제하는 코드가 없었다 → 래퍼가 OFC_FORCE=1 로 부른다.
세션 시작 경로(강제 없음)는 그대로 24시간 조절. 네트워크 대신 가짜 curl(종료 1). 각 단언의 기대값은 하나."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SH = ROOT / ".claude" / "scripts" / "check-official-features.sh"
BAT = ROOT / ".claude" / "scripts" / "run-official-features-check.bat"
BASH = shutil.which("bash")
need_bash = pytest.mark.skipif(BASH is None, reason="bash 없음")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _proj(tmp_path, flag_age_sec):
    p = tmp_path / "proj"
    (p / "plugins").mkdir(parents=True)
    st = p / ".claude" / "state"
    st.mkdir(parents=True)
    flag = st / ".changelog-last-check"
    flag.write_text("", encoding="utf-8")
    t = time.time() - flag_age_sec
    os.utime(flag, (t, t))
    fake = tmp_path / "fakebin"
    fake.mkdir()
    (fake / "curl").write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8", newline="\n")
    return p, fake


def _run_sh(p, fake, force):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(p)}
    env.pop("OFC_FORCE", None)
    if force:
        env["OFC_FORCE"] = "1"
    cmd = f'export PATH="$(cygpath -u "{fake}" 2>/dev/null || echo "{fake}"):$PATH"; chmod +x "$(cygpath -u "{fake}" 2>/dev/null || echo "{fake}")/curl"; bash "$(cygpath -u "{SH}" 2>/dev/null || echo "{SH}")"'
    return subprocess.run([BASH, "-c", cmd], env=env, capture_output=True, timeout=120, creationflags=NOWIN)


def _started(p):
    log = p / ".claude" / "logs" / "check-official-features.log"
    return log.is_file() and "official features check start" in log.read_text(encoding="utf-8", errors="replace")


@need_bash
def test_scheduled_force_runs_even_10s_before_24h(tmp_path):
    p, fake = _proj(tmp_path, 86390)          # 12-25 실측 그대로: 24시간에 10초 모자람
    _run_sh(p, fake, force=True)
    assert _started(p) is True


@need_bash
def test_session_start_path_still_throttled(tmp_path):
    p, fake = _proj(tmp_path, 3600)
    _run_sh(p, fake, force=False)
    assert _started(p) is False


@need_bash
def test_unforced_runs_after_24h(tmp_path):
    p, fake = _proj(tmp_path, 90000)
    _run_sh(p, fake, force=False)
    assert _started(p) is True


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 배치")
def test_wrapper_sets_force(tmp_path):
    p = tmp_path / "대상 폴더"
    s = p / ".claude" / "scripts"
    s.mkdir(parents=True)
    shutil.copy(BAT, s / BAT.name)
    (s / "check-official-features.sh").write_text('#!/usr/bin/env bash\necho "force=${OFC_FORCE:-}" > force.txt\nexit 0\n',
                                                   encoding="utf-8", newline="\n")
    r = subprocess.run([str(s / BAT.name)], capture_output=True, timeout=120, stdin=subprocess.DEVNULL, creationflags=NOWIN)
    if r.returncode != 0 and not (p / "force.txt").exists():
        pytest.skip("bash 를 찾지 못함 (기존 시험 test_bash_lookup_without_path 몫)")
    assert (p / "force.txt").read_text(encoding="utf-8").strip() == "force=1"
