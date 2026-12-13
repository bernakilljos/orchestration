"""12-14: audit-hardcoded 결과 파일에 시크릿 원문(GitHub PAT 등)이 그대로 기록되던 것 → 앞 4자 + [MASKED] · 일반 항목은 그대로."""
import importlib.util
import json
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]


def _load(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("ah_mask", KIT / ".claude" / "scripts" / "audit-hardcoded.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    # OUT 도 monkeypatch — tmp_path 내로 재설정
    monkeypatch.setattr(m, "OUT", tmp_path / ".claude" / "state" / "hardcoded-audit.json")
    return m


def test_secret_matches_are_masked_but_paths_kept(tmp_path, monkeypatch):
    fake_pat = "ghp_" + "A1b2C3d4" * 4 + "Zz9Y"                      # 36자 형식만 맞춘 가짜 값
    (tmp_path / "conf.py").write_text(f'TOKEN = "{fake_pat}"\nP = r"C:\\Users\\someone\\x"\n', encoding="utf-8")
    m = _load(tmp_path, monkeypatch)
    hits, _ = m.scan()
    pats = [h["match"] for h in hits["github_pat"]]
    assert pats and all(fake_pat not in x and x.endswith("[MASKED]") for x in pats)
    assert all(h["match"] for h in hits["users_path_win"])            # 일반 하드코딩 항목은 위치 확인용으로 그대로


def test_all_three_secret_types_masked(tmp_path, monkeypatch):
    """AWS, OpenAI, GitHub PAT 모두 마스킹되는지 검증."""
    fake_aws = "AKIA" + "B" * 16                      # AWS Access Key 형식
    fake_oai = "sk-" + "C" * 48                       # OpenAI key 형식
    fake_pat = "ghp_" + "A" * 36                      # GitHub PAT 형식

    (tmp_path / "secrets.py").write_text(
        f'AWS_KEY = "{fake_aws}"\nOPENAI_KEY = "{fake_oai}"\nGH_PAT = "{fake_pat}"\n',
        encoding="utf-8"
    )

    m = _load(tmp_path, monkeypatch)
    hits, _ = m.scan()

    # 모든 시크릿 타입에서 원문 없음 확인
    for secret_type in ("aws_key", "openai_key", "github_pat"):
        fake_vals = [fake_aws, fake_oai, fake_pat]
        secret_matches = [h["match"] for h in hits.get(secret_type, [])]
        for match_str in secret_matches:
            for fake_val in fake_vals:
                assert fake_val not in match_str, f"{secret_type} 에 원문 {fake_val} 발견: {match_str}"
            assert "[MASKED]" in match_str, f"{secret_type} 마스킹 미적용: {match_str}"


def test_json_output_file_no_raw_secrets(tmp_path, monkeypatch):
    """JSON 출력 파일에 원문 시크릿 없음 검증."""
    fake_aws = "AKIA" + "B" * 16
    fake_oai = "sk-" + "C" * 48
    fake_pat = "ghp_" + "A" * 36

    (tmp_path / "secrets.py").write_text(
        f'AWS_KEY = "{fake_aws}"\nOPENAI_KEY = "{fake_oai}"\nGH_PAT = "{fake_pat}"\n',
        encoding="utf-8"
    )

    m = _load(tmp_path, monkeypatch)
    m.main()  # 메인 함수 실행 → JSON 파일 생성

    out_file = tmp_path / ".claude" / "state" / "hardcoded-audit.json"
    assert out_file.exists(), f"JSON 파일 미생성: {out_file}"

    content = out_file.read_text(encoding="utf-8")

    # JSON 파일에 원문 미포함 확인
    for fake_val in [fake_aws, fake_oai, fake_pat]:
        assert fake_val not in content, f"JSON 파일에 원문 발견: {fake_val}"

    # JSON 파싱 가능한지 확인
    result = json.loads(content)
    assert result["status"] in ("PASS", "WARN", "CRITICAL")
    assert "counts" in result

    # 시크릿 카운트 확인 (3개 타입 각 1개씩 감지)
    assert result["counts"].get("aws_key", 0) >= 1
    assert result["counts"].get("openai_key", 0) >= 1
    assert result["counts"].get("github_pat", 0) >= 1


def test_stdout_no_raw_secrets(tmp_path, monkeypatch, capsys):
    """stdout/stderr 출력에 원문 시크릿 없음 검증."""
    fake_aws = "AKIA" + "B" * 16
    fake_oai = "sk-" + "C" * 48
    fake_pat = "ghp_" + "A" * 36

    (tmp_path / "secrets.py").write_text(
        f'AWS_KEY = "{fake_aws}"\nOPENAI_KEY = "{fake_oai}"\nGH_PAT = "{fake_pat}"\n',
        encoding="utf-8"
    )

    m = _load(tmp_path, monkeypatch)
    m.main()  # 실행

    captured = capsys.readouterr()
    combined = captured.out + captured.err

    # stdout/stderr에 원문 미포함
    for fake_val in [fake_aws, fake_oai, fake_pat]:
        assert fake_val not in combined, f"콘솔 출력에 원문 발견: {fake_val}"

    # CRITICAL 상태 표시 (3개 시크릿 감지되므로)
    assert "CRITICAL" in combined
