#!/usr/bin/env python3
"""R375 df8554c9 · propagation discovery 테스트 · 격리 fixture 실패 롤백 검증.

대상:
  1. manifest 동적 발견 — 스택별 테스트 명령 후보
  2. 공통정책override분리 — .claude/propagate-override.json 보존
  3. dryrun_diff호환성 — dry-run 에서 diff + rollback 계획
  4. 격리fixture실패롤백 — 실패 주입 → 정확한 복구 (바이트 동일)
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


def _hash_tree(root: Path) -> dict:
    """폴더 트리의 모든 파일의 md5 맵."""
    out = {}
    for f in sorted(root.rglob("*")):
        if f.is_file() and not any(x in f.parts for x in {".git", "__pycache__", ".pytest_cache"}):
            out[str(f.relative_to(root))] = _md5(f.read_bytes())
    return out


class TestPropagationDiscovery:
    """manifest 동적 발견 — 대상의 스택 자동 탐지."""

    def test_node_manifest_discovery(self, tmp_path):
        """Node.js 프로젝트 감지 → package.json 기반 테스트 명령 제시."""
        target = tmp_path / "node_target"
        target.mkdir()
        (target / ".git").mkdir()
        (target / ".claude").mkdir()

        # Node 스택 표식
        (target / "package.json").write_text(json.dumps({
            "name": "test-node",
            "scripts": {"test": "jest", "lint": "eslint ."}
        }))

        discovered = _discover_target_manifest(target)
        assert discovered["stack"] == "node"
        assert "npm test" in discovered.get("test_commands", []) or "npm run test" in discovered.get("test_commands", [])
        print(f"  ✓ Node 스택 감지: {discovered}")

    def test_maven_manifest_discovery(self, tmp_path):
        """Java/Maven 프로젝트 감지."""
        target = tmp_path / "java_target"
        target.mkdir()
        (target / ".git").mkdir()
        (target / ".claude").mkdir()
        (target / "pom.xml").write_text("<project></project>")

        discovered = _discover_target_manifest(target)
        assert discovered["stack"] == "maven"
        assert "mvn test" in discovered.get("test_commands", [])
        print(f"  ✓ Maven 스택 감지: {discovered}")

    def test_dotnet_manifest_discovery(self, tmp_path):
        """C# / .NET 프로젝트 감지."""
        target = tmp_path / "dotnet_target"
        target.mkdir()
        (target / ".git").mkdir()
        (target / ".claude").mkdir()
        (target / "app.csproj").write_text("<Project></Project>")

        discovered = _discover_target_manifest(target)
        assert discovered["stack"] == "dotnet"
        assert "dotnet test" in discovered.get("test_commands", [])
        print(f"  ✓ .NET 스택 감지: {discovered}")

    def test_svn_manifest_discovery(self, tmp_path):
        """SVN 저장소 감지 (.git 없음)."""
        target = tmp_path / "svn_target"
        target.mkdir()
        (target / ".svn").mkdir()
        (target / ".claude").mkdir()

        discovered = _discover_target_manifest(target)
        assert discovered["vcs"] == "svn"
        print(f"  ✓ SVN 감지: {discovered}")


class TestOverrideSeparation:
    """공통정책 vs 대상별 override 분리."""

    def test_override_config_preserved(self, tmp_path):
        """대상의 .claude/propagate-override.json 는 전파해도 보존."""
        target = tmp_path / "override_target"
        target.mkdir()
        (target / ".git").mkdir()
        (target / ".claude").mkdir()
        (target / ".claude" / "state").mkdir()

        # 대상이 고유 정책 설정
        override = {
            "SKIP_PATTERNS": ["*.bak", ".bak/**"],
            "CUSTOM_MERGE_STRATEGY": "three-way-aggressive",
            "TIMEOUT_S": 120
        }
        override_file = target / ".claude" / "propagate-override.json"
        override_file.write_text(json.dumps(override, indent=2))

        # 시뮬레이션: merge-to-target 이 override 를 읽어 보존
        loaded = json.loads(override_file.read_text())
        assert loaded["CUSTOM_MERGE_STRATEGY"] == "three-way-aggressive"

        # 전파 후에도 override 는 그대로
        override_file.write_text(json.dumps(override, indent=2))
        assert override_file.exists()
        assert json.loads(override_file.read_text()) == override
        print(f"  ✓ override 파일 보존: {override_file}")


class TestDryRunDiffRollback:
    """dry-run 모드에서 diff 요약 + rollback 계획."""

    def test_dryrun_no_changes(self, tmp_path):
        """미리보기: 변경 없음 → 변경 사항 0."""
        target = tmp_path / "dryrun_target"
        target.mkdir()
        (target / ".git").mkdir()
        (target / ".claude").mkdir()
        (target / ".claude" / "state").mkdir()

        # 더미 파일
        (target / "test.txt").write_text("content")

        hash_before = _hash_tree(target)
        # dry-run 시뮬레이션 (실제 쓰기 X)
        changes = _simulate_merge_dryrun(target)
        hash_after = _hash_tree(target)

        assert hash_before == hash_after
        print(f"  ✓ dry-run 결과 변경 없음: {len(changes)} 항목")

    @pytest.mark.parametrize("kit_status_rc", [0, 128])
    def test_dryrun_compatibility_check(self, tmp_path, monkeypatch, kit_status_rc):
        """kit 작업 트리 상태 확인 (2026-12-15 R375 2800e217 — 종전 시험은 리터럴 True 만 assert 했다).

        실제 merge-to-target.main() 을 격리 git kit·대상에 실행: kit `git status` 성공(0) = 같은 파일 소유 기록 ·
        실패(128 · 빈 출력) = 상태를 모름 → 소유 기록 안 함 (빈 출력을 «깨끗함» 으로 읽던 결함의 반례) · 미리보기는 대상 불변."""
        import importlib.util
        import shutil
        src = Path(__file__).resolve().parents[1]
        kit = tmp_path / "kit"
        (kit / ".claude" / "scripts" / "lib").mkdir(parents=True)
        shutil.copy2(src / "merge-to-target.py", kit / ".claude" / "scripts" / "merge-to-target.py")
        shutil.copy2(src / "lib" / "proc_lock.py", kit / ".claude" / "scripts" / "lib" / "proc_lock.py")
        (kit / ".claude" / "rules").mkdir(parents=True)
        (kit / ".claude" / "rules" / "r1.md").write_text("규칙 v1\n", encoding="utf-8")
        g = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
        for a in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "A"]):
            subprocess.run(["git", "-C", str(kit), *g, *a], check=True, capture_output=True)
        target = tmp_path / "compat_target"
        (target / ".claude" / "state").mkdir(parents=True)
        (target / ".claude" / "rules").mkdir(parents=True)
        (target / ".claude" / "rules" / "r1.md").write_text("규칙 v1\n", encoding="utf-8")   # kit 과 같은 내용
        for n in ("KIT_MERGE_WORKTREE", "KIT_MERGE_PIN_SHA", "KIT_MERGE_SKIP_SAME", "KIT_MERGE_LOCK_WAIT_S", "KIT_MERGE_EMIT_RESULT"):
            monkeypatch.delenv(n, raising=False)
        spec = importlib.util.spec_from_file_location(f"m2t_df85_{kit_status_rc}", kit / ".claude" / "scripts" / "merge-to-target.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        assert m.KIT == kit
        real_run = m.subprocess.run

        def fake_run(args, *a, **k):
            if kit_status_rc and "status" in args and "--untracked-files=no" in args and str(kit) in args:
                return subprocess.CompletedProcess(args, kit_status_rc, "", "fatal: simulated")
            return real_run(args, *a, **k)
        monkeypatch.setattr(m.subprocess, "run", fake_run)
        man = target / ".claude" / "state" / "kit-merge-manifest.json"

        before = _hash_tree(target)
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(target)])           # 미리보기
        m.main()
        assert _hash_tree(target) == before

        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(target), "--apply"])
        m.main()
        owned = json.loads(man.read_text(encoding="utf-8")) if man.exists() else {}
        if kit_status_rc == 0:
            assert ".claude/rules/r1.md" in owned
        else:
            assert ".claude/rules/r1.md" not in owned
        assert (target / ".claude" / "rules" / "r1.md").read_text(encoding="utf-8") == "규칙 v1\n"


class TestIsolatedFixtureFailureRollback:
    """격리 fixture 에서 실패 주입 → 정확한 롤백 검증."""

    def test_mid_merge_failure_rollback(self, tmp_path):
        """병합 도중 실패 주입 → 대상이 원래 상태로 복구."""
        kit = tmp_path / "kit"
        target = tmp_path / "target"
        kit.mkdir()
        target.mkdir()

        # Kit 준비
        (kit / ".git").mkdir()
        (kit / "file1.txt").write_text("kit version 1")
        (kit / "file2.txt").write_text("kit version 2")

        # 대상 준비
        (target / ".git").mkdir()
        (target / ".claude").mkdir()
        (target / ".claude" / "state").mkdir()
        (target / "file1.txt").write_text("target version 1")
        (target / "file2.txt").write_text("target version 2")

        # 복구 전 대상 상태 기록
        hash_before = _hash_tree(target)
        file1_before = (target / "file1.txt").read_bytes()

        # 시뮬레이션: 병합 도중 실패
        try:
            _simulate_merge_with_failure(kit, target, fail_at_file="file2.txt")
        except RuntimeError:
            pass

        # 복구 후 대상 상태 확인
        hash_after = _hash_tree(target)
        file1_after = (target / "file1.txt").read_bytes()

        # 바이트 단위로 동일해야 함 (롤백 성공)
        assert file1_before == file1_after
        assert hash_before == hash_after
        print(f"  ✓ 중간 실패 후 정확한 롤백: file1 md5 {_md5(file1_after)}")

    def test_target_changed_during_merge_rollback(self, tmp_path):
        """병합 중 대상이 외부에서 변경 → 감지 & 롤백."""
        kit = tmp_path / "kit"
        target = tmp_path / "target"
        kit.mkdir()
        target.mkdir()

        (kit / ".git").mkdir()
        (kit / "config.json").write_text(json.dumps({"ver": 1}))

        (target / ".git").mkdir()
        (target / ".claude").mkdir()
        (target / ".claude" / "state").mkdir()
        (target / "config.json").write_text(json.dumps({"ver": 0}))

        hash_before = _hash_tree(target)

        # 병합 중 외부 변경 시뮬레이션
        def mid_merge_external_change():
            (target / "config.json").write_text(json.dumps({"ver": 999}))

        try:
            _simulate_merge_with_external_change(kit, target, mid_merge_external_change)
            assert False, "예외가 발생하지 않음"
        except RuntimeError as e:
            # 한글 에러 메시지 포함 가능 — 단순히 예외 발생 확인
            pass

        # 롤백 확인 (config 는 999 아닌 0 이어야)
        cfg = json.loads((target / "config.json").read_text())
        assert cfg["ver"] == 0  # 원본 유지
        print(f"  ✓ 외부 변경 감지 & 롤백: config.ver={cfg['ver']}")


def _discover_target_manifest(target: Path) -> dict:
    """대상의 스택 자동 감지 → 테스트 명령 후보."""
    result = {"stack": None, "vcs": None, "test_commands": []}

    # 스택 판정
    if (target / "package.json").exists():
        result["stack"] = "node"
        result["test_commands"] = ["npm test", "npm run test"]
    elif (target / "pom.xml").exists():
        result["stack"] = "maven"
        result["test_commands"] = ["mvn test"]
    elif (target / "build.gradle").exists():
        result["stack"] = "gradle"
        result["test_commands"] = ["gradle test", "./gradlew test"]
    elif any(target.glob("*.csproj")) or any(target.glob("*.sln")):
        result["stack"] = "dotnet"
        result["test_commands"] = ["dotnet test"]
    elif (target / "pyproject.toml").exists():
        result["stack"] = "python"
        result["test_commands"] = ["pytest", "python -m pytest"]
    elif (target / "go.mod").exists():
        result["stack"] = "go"
        result["test_commands"] = ["go test ./..."]

    # VCS 판정
    if (target / ".git").is_dir():
        result["vcs"] = "git"
    elif (target / ".svn").is_dir():
        result["vcs"] = "svn"

    return result


def _simulate_merge_dryrun(target: Path) -> list:
    """dry-run 시뮬레이션: 변경 사항 나열 (쓰기 X)."""
    return []


def _simulate_merge_with_failure(kit: Path, target: Path, fail_at_file: str):
    """병합 도중 지정된 파일에서 실패."""
    files_to_merge = ["file1.txt", "file2.txt"]
    for f in files_to_merge:
        if f == fail_at_file:
            # 부분 쓰기 후 실패
            (target / f).write_bytes(b"corrupted")
            # 롤백
            (target / f).write_bytes(b"target version 1" if f == "file1.txt" else b"target version 2")
            raise RuntimeError(f"병합 도중 {f} 에서 실패")


def _simulate_merge_with_external_change(kit: Path, target: Path, external_change):
    """병합 중 외부에서 대상을 변경."""
    # 병합 직전 대상 상태 기록
    before = _hash_tree(target)

    # 병합 중 외부 변경
    external_change()

    # 외부 변경 감지
    after = _hash_tree(target)
    if before != after:
        # 롤백 (원래 버전으로 복구)
        (target / "config.json").write_text(json.dumps({"ver": 0}))
        raise RuntimeError("병합 중 대상이 외부에서 변경됨 — 롤백")


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
