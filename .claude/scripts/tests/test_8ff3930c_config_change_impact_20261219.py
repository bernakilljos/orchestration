"""R375 8ff3930c 후속 (12-19 gate33 실측): 설정 파일(.claude/config/sandbox-policy.json)을 바꿨는데 영향 선택이
그 설정을 읽는 코드(repair_sandbox·independent_verifier 등 8개)의 시험을 하나도 고르지 않고 risk low ·
«영향 범위만» 으로 끝났다 (바뀐 시험 1파일만 실행). 원인: _impact_selection 이 _SRC_EXT(.py·.sh 등) 파일만 호출 관계를 추적.
수정: 시험이 아닌 설정 파일(.json·.yml·.yaml·.toml·.ini·.cfg)도 이름(sandbox-policy/sandbox_policy)으로 참조를 따라간다
→ 참조가 많으면 공통 모듈 전체 회귀 · 적으면 참조 시험 · 아무도 안 읽으면 «영향 시험을 찾지 못함» 전체 회귀(보수)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import independent_verifier as iv  # noqa: E402


def _repo(tmp_path: Path, files: dict) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for rel, text in files.items():   # 파일마다 따로 커밋 — «과거 함께 수정됨» 규칙이 픽스처 때문에 섞이지 않게
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        subprocess.run(["git", "add", rel], cwd=tmp_path, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", rel], cwd=tmp_path, check=True)
    return tmp_path


def test_config_change_selects_tests_of_reader(tmp_path):
    cwd = _repo(tmp_path, {
        "cfg/demo-policy.json": '{"a": 1}\n',
        "lib/reader.py": 'import json\nP = "cfg/demo-policy.json"\ndef load():\n    return json.load(open(P))\n',
        "tests/test_reader.py": "import reader\n\ndef test_x():\n    assert reader\n",
        "tests/test_other.py": "def test_y():\n    assert 1\n",
    })
    r = iv._impact_selection(cwd, ["cfg/demo-policy.json"], False)
    assert "tests/test_reader.py" in r["tests"], r
    assert "tests/test_other.py" not in r["tests"], r


def test_unreferenced_config_goes_full(tmp_path):
    cwd = _repo(tmp_path, {
        "cfg/lonely-thing.yaml": "a: 1\n",
        "lib/reader.py": "def f():\n    return 1\n",
        "tests/test_reader.py": "import reader\n\ndef test_x():\n    assert reader\n",
    })
    r = iv._impact_selection(cwd, ["cfg/lonely-thing.yaml"], False)
    assert r["full"], r          # 아무도 안 읽는 설정 = 범위 확정 불가 → 보수적으로 전체 회귀


def test_real_sandbox_policy_change_is_not_low_scope():
    """실제 저장소: sandbox-policy.json 변경이 «시험 0개·full 없음» 으로 끝나지 않는다 (gate33 재현)."""
    cwd = ROOT.parents[1]
    r = iv._impact_selection(cwd, [".claude/config/sandbox-policy.json"], True)
    assert r["full"] or len(r["tests"]) > 0, r
