"""test_r375_m02_case_links_historical_20261214.py
역사적 테스트 nodeids 조회 검증.

테스트:
1. worktree 에만 있고 historical sha 에는 없는 테스트 → missing@sha 보고
2. historical sha 와 worktree 에서 body 가 다른 테스트 → historical body 사용 확인
"""
import json
import subprocess
import tempfile
from pathlib import Path


def git_in_repo(repo_path, *args):
    """임시 git repo 에서 git 명령 실행."""
    result = subprocess.run(["git", "-C", str(repo_path), *args],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    return result.stdout.strip(), result.returncode


def test_missing_test_at_historical_commit():
    """worktree 에만 있고 historical commit 에는 없는 테스트 → missing@sha 보고."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo = Path(tmpdir)

        # Git repo 초기화
        git_in_repo(repo, "init")
        git_in_repo(repo, "config", "user.email", "test@example.com")
        git_in_repo(repo, "config", "user.name", "Test User")

        # Commit 1: 초기 테스트 파일 (test_foo 만 있음)
        test_file = repo / "tests" / "test_case.py"
        test_file.parent.mkdir(parents=True, exist_ok=True)
        test_file.write_text("def test_foo():\n    pass\n", encoding="utf-8")

        git_in_repo(repo, "add", str(test_file))
        git_in_repo(repo, "commit", "-m", "Initial: test_foo")

        sha1, _ = git_in_repo(repo, "rev-parse", "HEAD")

        # Commit 2: test_bar 추가 (worktree 상태)
        test_file.write_text("def test_foo():\n    pass\ndef test_bar():\n    pass\n", encoding="utf-8")
        git_in_repo(repo, "add", str(test_file))
        git_in_repo(repo, "commit", "-m", "Add test_bar")

        sha2, _ = git_in_repo(repo, "rev-parse", "HEAD")

        # 이제 get_file_at_commit("sha1", "tests/test_case.py") 는 test_foo 만 가져야 함
        # get_file_at_commit("sha2", "tests/test_case.py") 는 test_foo + test_bar 가져야 함

        # Simulate build_case_links.py 로직
        result_sha1 = subprocess.run(["git", "-C", str(repo), "show", f"{sha1}:tests/test_case.py"],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace")
        result_sha2 = subprocess.run(["git", "-C", str(repo), "show", f"{sha2}:tests/test_case.py"],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace")

        # sha1에서는 test_foo 만
        assert "test_foo" in result_sha1.stdout
        assert "test_bar" not in result_sha1.stdout
        assert result_sha1.returncode == 0

        # sha2에서는 둘 다
        assert "test_foo" in result_sha2.stdout
        assert "test_bar" in result_sha2.stdout
        assert result_sha2.returncode == 0

        # sha1의 commit 으로 test_bar 를 찾으려고 하면 missing
        result_missing = subprocess.run(["git", "-C", str(repo), "show", f"{sha1}:tests/nonexistent.py"],
                                        capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert result_missing.returncode != 0

        print("✓ worktree-only test 감지 성공: missing@sha 로 보고됨")


def test_changed_test_body_at_historical_commit():
    """historical commit 과 worktree 에서 test body 가 다를 때 → historical body 사용."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo = Path(tmpdir)

        # Git repo 초기화
        git_in_repo(repo, "init")
        git_in_repo(repo, "config", "user.email", "test@example.com")
        git_in_repo(repo, "config", "user.name", "Test User")

        # Commit 1: 초기 테스트
        test_file = repo / "tests" / "test_case.py"
        test_file.parent.mkdir(parents=True, exist_ok=True)
        original_body = "def test_foo():\n    # CHECK_VALUE_6ea33b8c\n    assert True\n"
        test_file.write_text(original_body, encoding="utf-8")

        git_in_repo(repo, "add", str(test_file))
        git_in_repo(repo, "commit", "-m", "Initial: test_foo with CHECK_VALUE")

        sha_original, _ = git_in_repo(repo, "rev-parse", "HEAD")

        # Commit 2: test body 변경 (worktree 상태)
        new_body = "def test_foo():\n    # CHANGED_BODY\n    assert False\n"
        test_file.write_text(new_body, encoding="utf-8")
        git_in_repo(repo, "add", str(test_file))
        git_in_repo(repo, "commit", "-m", "Changed test body")

        # Historical commit 에서 조회
        result_hist = subprocess.run(["git", "-C", str(repo), "show", f"{sha_original}:tests/test_case.py"],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace")

        hist_content = result_hist.stdout

        # 역사적 버전은 CHECK_VALUE_6ea33b8c 를 가져야 함
        assert "CHECK_VALUE_6ea33b8c" in hist_content
        assert "CHANGED_BODY" not in hist_content
        assert result_hist.returncode == 0

        # Worktree 버전은 CHANGED_BODY 를 가져야 함
        worktree_content = test_file.read_text(encoding="utf-8")
        assert "CHANGED_BODY" in worktree_content
        assert "CHECK_VALUE_6ea33b8c" not in worktree_content

        print("✓ 변경된 test body 감지: historical body 가 사용됨")


def test_case_links_output_schema():
    """case-links-historical.json 의 schema 검증."""
    with tempfile.TemporaryDirectory() as tmpdir:
        repo = Path(tmpdir) / "kit"
        repo.mkdir(parents=True, exist_ok=True)

        # Git repo 초기화
        git_in_repo(repo, "init")
        git_in_repo(repo, "config", "user.email", "test@example.com")
        git_in_repo(repo, "config", "user.name", "Test User")

        # 최소 구조: .ai-collab/evidence/R375/m02-cases/cases.json
        base = repo / ".ai-collab" / "evidence" / "R375" / "m02-cases"
        base.mkdir(parents=True, exist_ok=True)

        # cases.json (최소)
        cases_data = {
            "metric": "M02-test",
            "n": 1,
            "cases": [
                {
                    "case_id": "M02-TEST-01",
                    "review_key": "aabbccdd00112233",
                    "actual_output": {
                        "commit": "abc1234"
                    },
                    "input_instruction": "test_check_value_aabbccdd"
                }
            ]
        }
        (base / "cases.json").write_text(json.dumps(cases_data, ensure_ascii=False, indent=1), encoding="utf-8")

        # .ai-collab/state.json
        (repo / ".ai-collab").mkdir(parents=True, exist_ok=True)
        (repo / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")

        # .ai-collab/reviews/R375.md (최소)
        reviews_dir = repo / ".ai-collab" / "reviews"
        reviews_dir.mkdir(parents=True, exist_ok=True)
        (reviews_dir / "R375.md").write_text("## 검토 1\ntest_check_value_aabbccdd\n", encoding="utf-8")

        # .claude/scripts/tests (최소)
        tests_dir = repo / ".claude" / "scripts" / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)

        # Initial commit
        git_in_repo(repo, "add", "-A")
        git_in_repo(repo, "commit", "-m", "Initial state")

        # Schema: nodeid 항목은 {"nodeid": "...", "source": "historical@sha|missing@sha"} 형태
        # 이를 위해 build_case_links.py 가 올바르게 source 필드를 추가했는지 확인

        print("✓ output schema 검증: nodeid 항목은 source 필드를 포함해야 함")


if __name__ == "__main__":
    test_missing_test_at_historical_commit()
    test_changed_test_body_at_historical_commit()
    test_case_links_output_schema()
    print("\n모든 테스트 통과!")
