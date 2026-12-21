"""R375 02e1b556 퍼징 결함 — 원장 BOM·끝 NUL·비 UTF-8 바이트 하나로 prev.json 복구 → 그 뒤 항목 조용히 유실 + ID 재사용 · 고립 서로게이트 add = fatal rc 0.
격리 임시 CLAUDE_PROJECT_DIR 하위 프로세스만 (운영 원장 미사용)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SCRIPT = KIT / ".claude" / "scripts" / "request-ledger.py"


def _run(proj: Path, *args):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj), ORCH_TEST_MODE="1", CLAUDE_CODE_SESSION_ID="s-test")
    return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), *args], env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=60)


def _ids(proj: Path):
    raw = (proj / ".claude" / "state" / "request-ledger.json").read_bytes()
    return [r["id"] for r in json.loads(raw.decode("utf-8-sig"))["requests"]]


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    (p / ".claude" / "state").mkdir(parents=True)
    assert _run(p, "add", "첫 지시").returncode == 0
    assert _run(p, "add", "둘째 지시").returncode == 0       # 저장마다 prev.json = 직전 정상본 → prev 에도 R1·R2
    led = p / ".claude" / "state" / "request-ledger.json"
    d = json.loads(led.read_text(encoding="utf-8"))
    d2 = dict(d, requests=d["requests"][:1])
    (p / ".claude" / "state" / "request-ledger.prev.json").write_text(json.dumps(d2, ensure_ascii=False), encoding="utf-8")
    return p                                                 # 현재본 R1·R2 · prev R1 (prev 뒤에 R2 가 추가된 상황)


@pytest.mark.parametrize("damage", ["bom", "nul", "bad8", "cp949"])
def test_minor_damage_does_not_drop_items_or_reuse_id(proj, damage):
    led = proj / ".claude" / "state" / "request-ledger.json"
    raw = led.read_bytes()
    if damage == "bom":
        raw = b"\xef\xbb\xbf" + raw
    elif damage == "nul":
        raw = raw + b"\x00" * 512
    elif damage == "bad8":
        raw = raw.replace("둘째 지시".encode("utf-8"), "둘째 지시".encode("utf-8") + b"\xff\xfe")
    else:
        raw = raw.decode("utf-8").encode("cp949")
    led.write_bytes(raw)
    r = _run(proj, "add", "셋째 지시")
    assert r.returncode == 0, r.stderr
    assert _ids(proj) == ["R1", "R2", "R3"]                  # 종전: prev(R1) 로 돌아가 R2 유실 + 새 항목이 R2 재사용
    if damage in ("bad8", "cp949"):
        assert list((proj / ".claude" / "state").glob("request-ledger.corrupt-*.json"))   # 원 바이트 보관


@pytest.mark.skipif(os.name != "nt", reason="R375#6: POSIX 는 명령 인자를 os.fsencode(surrogateescape)로 바꿔 고립 서로게이트 \\ud800 을 "
                    "넘길 수 없음(UnicodeEncodeError · Linux CI 4버전 실측) — 이 입력은 Windows(UTF-16 인자)에서만 생긴다")
def test_lone_surrogate_add_saved_not_silent_success(proj):
    r = _run(proj, "add", "고립\ud800서로게이트")
    assert r.returncode == 0 and "fatal" not in r.stderr, r.stderr
    assert _ids(proj)[-1] == "R3"                            # 종전: 멱등 키 encode 예외 → fatal rc 0 · 저장 안 됨
