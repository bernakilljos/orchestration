"""12-26 설계 검증 36차 반례 — 셸 쓰기 판정 우회(#3~#9)·오탐(#10·#11)·예약 차단 오탐(#12)·연결 폴더 정리(#13).
환경 변수 TS_SRC 로 옛 판 target_scope.py 지정 (역검증)."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("TS_SRC") or ROOT / ".claude" / "scripts" / "lib" / "target_scope.py")
K = ".claude/hooks/x.py"


@pytest.fixture(scope="module")
def ts():
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    spec = importlib.util.spec_from_file_location("ts_r36", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _hits(ts, cmd):
    return any(p.replace("\\", "/").rstrip("/").endswith("hooks/x.py") for p, _k in ts.shell_write_targets(cmd))


@pytest.mark.parametrize("cmd", [
    "rm \\\n .claude/hooks/x.py",                                   # #3 줄 잇기
    r"rm .claude/hooks/\x.py",                                      # #3 셸 이스케이프
    "(cd .);rm .claude/hooks/x.py",                                 # #4 구두점 묶음
    "true&&(rm .claude/hooks/x.py)",
    "echo $((1<<2)); rm .claude/hooks/x.py",
    "sudo -u root rm .claude/hooks/x.py",                           # #5 앞 낱말 옵션 값
    "nice -n 5 rm .claude/hooks/x.py",
    "timeout -s KILL 5 rm .claude/hooks/x.py",
    "timeout 1.5 rm .claude/hooks/x.py",
    "Remove-Item -Force -ErrorAction SilentlyContinue .claude\\hooks\\x.py",   # #6 PowerShell
    "Remove-Item a.txt, .claude\\hooks\\x.py",
    "Copy-Item -Path src\\x.py -Destination .claude\\hooks",
    "cp --target-directory=.claude/hooks src/x.py",                 # #7
    "echo hi >&.claude/hooks/x.py",
    "git checkout HEAD .claude/hooks/x.py",                         # #8
    "git -C . rm .claude/hooks/x.py",
    "rm $'.claude/hooks/x.py'",                                     # #9
    "echo `rm .claude/hooks/x.py`",
    "echo \"$(rm .claude/hooks/x.py)\"",
    "bash <<'EOF'\nrm .claude/hooks/x.py\nEOF",                     # 셸 heredoc 본문 = 실행
])
def test_bypass_now_caught(ts, cmd):
    assert _hits(ts, cmd)


@pytest.mark.parametrize("cmd", [
    "cat <<'EOF' > note.txt\nrm .claude/hooks/x.py\nEOF",           # #10 따옴표 구분자 heredoc = 데이터
    "git commit -m \"정리\nrm .claude/hooks/x.py 는 하지 않음\"",      # #11 여러 줄 따옴표 문장
    "rm tmp.txt # 예전에 .claude/hooks/x.py 를 지웠음",              # #11 주석
    "cat <<EOF\n  EOF\nrm .claude/hooks/x.py 는 막는다\nEOF",         # #11 끝 줄은 정확히
    "mv -t .claude/hooks src/note.txt",                             # #11 mv -t 폴더는 삭제 대상 아님
])
def test_data_mentions_not_targets(ts, cmd):
    assert not _hits(ts, cmd)
    assert not any(p.rstrip("/") == ".claude/hooks" and k == "delete" for p, k in ts.shell_write_targets(cmd))


def _target(tmp_path):
    t = tmp_path / "proj"
    (t / ".claude" / "state").mkdir(parents=True)
    (t / ".claude" / "state" / "kit-merge-manifest.json").write_text("{}", encoding="utf-8")
    return t


@pytest.mark.parametrize("prompt", ["회계 원장 전수 점검 매일", "결제 push 알림 설계 검증", "로그인 화면 설계 검증 후 커밋",
                                    "주방 kit 상품 페이지 결함 찾기"])
def test_product_schedule_not_blocked(ts, tmp_path, prompt):
    assert ts.kit_loop_block(prompt, _target(tmp_path)) == ""


@pytest.mark.parametrize("prompt", ["설계-검증 — 하위 에이전트로", "설계·검증 후 게이트"])
def test_punctuation_variant_blocked(ts, tmp_path, prompt):
    assert ts.kit_loop_block(prompt, _target(tmp_path)) != ""


@pytest.mark.skipif(os.name != "nt", reason="연결 폴더(junction) = Windows")
def test_prune_skips_junction_to_kit_rules(ts, tmp_path):
    k, t = tmp_path / "kit", tmp_path / "tgt"
    (k / ".claude" / "rules").mkdir(parents=True)
    (t / ".claude").mkdir(parents=True)
    (k / ".claude" / "rules" / "ko.md").write_bytes(b"---\nscope: kit\n---\n# kit only\n")
    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(t / ".claude" / "rules"), str(k / ".claude" / "rules")],
                   capture_output=True, creationflags=0x08000000)
    if not (t / ".claude" / "rules").exists():
        pytest.skip("연결 폴더를 만들 수 없음")
    ts.prune_kit_rules(k, t)
    assert (k / ".claude" / "rules" / "ko.md").exists()


# ── 38차 D1·D2·D3: 실제 키트 점검 문구는 막고 제품 문구는 통과 ──
@pytest.mark.parametrize("prompt", ["[10분 주기 자기 결함 점검] 지난 10분 사용자 지시↔응답·도구 결과 대조",
                                    "10분마다 결함 찾기 반복 · 원장 기록", "[10분 협업 점검] 원장 대조 · push"])
def test_round38_kit_loop_prompts_blocked(ts, tmp_path, prompt):
    assert ts.kit_loop_block(prompt, _target(tmp_path)) != ""


@pytest.mark.parametrize("prompt", ["결제 API 게이트웨이 설계 검증", "10분마다 서버 결함 점검", "회계 원장 전수 점검 매일"])
def test_round38_product_prompts_pass(ts, tmp_path, prompt):
    assert ts.kit_loop_block(prompt, _target(tmp_path)) == ""


# ── 38차 D6·D7: 커밋 메시지 heredoc · 작은따옴표 · 역슬래시 백틱은 데이터 / 실제 실행은 그대로 ──
@pytest.mark.parametrize("cmd", [
    "git commit -m \"$(cat <<'EOF'\nrm .claude/hooks/x.py 는 하지 않음\nEOF\n)\"",
    "cat > \"$OUT\" <<'EOF'\nrm .claude/hooks/x.py\nEOF",
    "echo '$(rm .claude/hooks/x.py)' > note.txt",
    "git commit -m 'docs: `rm .claude/hooks/x.py` 금지'",
    'echo "\\`rm .claude/hooks/x.py\\`"',
])
def test_round38_data_not_targets(ts, cmd):
    assert not _hits(ts, cmd)


@pytest.mark.parametrize("cmd", [
    "bash <<'EOF'\nrm .claude/hooks/x.py\nEOF",
    "$SHELL <<'EOF'\nrm .claude/hooks/x.py\nEOF",
    'echo "$(rm .claude/hooks/x.py)"',
    "echo `rm .claude/hooks/x.py`",
    "timeout 5 bash <<'EOF'\nrm .claude/hooks/x.py\nEOF",
])
def test_round38_real_runs_still_caught(ts, cmd):
    assert _hits(ts, cmd)


# ── 39차 #7·#8: heredoc 을 셸로 파이프하면 본문은 실행 · 제품 예약의 «결함 점검»·«웹훅» 은 통과 ──
@pytest.mark.parametrize("cmd", ["cat <<'EOF' | bash\nrm .claude/hooks/x.py\nEOF",
                                 "cat <<EOF | sh -s\nrm .claude/hooks/x.py\nEOF"])  # xargs 로 넘긴 본문 목록은 D8(남은 결함)
def test_round39_heredoc_piped_to_shell_caught(ts, cmd):
    assert _hits(ts, cmd)


@pytest.mark.parametrize("prompt", ["전파 모델 결함 점검", "10분마다 회계 원장 결함 점검"])  # «웹훅» 은 종류 낱말 금지 계약(test_no_project_name_or_kind) 때문에 남김
def test_round39_product_loop_prompts_pass(ts, tmp_path, prompt):
    assert ts.kit_loop_block(prompt, _target(tmp_path)) == ""


# ── 39차 #16: 세션 요약 훅이 확인 못 한 대기 수를 0 으로 쓰지 않는다 ──
def test_round39_recap_unmeasured_not_zero(tmp_path):
    import shutil
    import subprocess
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    hook = Path(os.environ.get("RECAP_HOOK") or Path(__file__).resolve().parents[2] / "hooks" / "session-start-recap.sh")
    (tmp_path / "plugins").mkdir()
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "orca.db").write_bytes(b"not a database" * 50)
    subprocess.run([bash, str(hook)], env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}, capture_output=True, timeout=60)
    md = (st / "session-recap-current.md").read_text(encoding="utf-8")
    assert "Pending tasks: 확인 못 함" in md
