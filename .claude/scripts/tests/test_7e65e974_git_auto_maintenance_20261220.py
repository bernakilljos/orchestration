"""R375 7e65e974: 시험 중 git 자동 정리(maintenance --auto·gc --auto) 끄기 — conftest._quiet_git_auto_maintenance.

실측(.ai-collab/evidence/R375/7e65e974_child_kinds_20261220.json): test_review_queue_r375.py 1회에 git maintenance 자식 66개 → 수정 뒤 0.
"""
import os
import shutil
import subprocess

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("_conftest_7e65", Path(__file__).with_name("conftest.py"))
cf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cf)


def test_quiet_sets_both_keys_on_empty_env():
    env = {}
    cf._quiet_git_auto_maintenance(env)
    assert env["GIT_CONFIG_COUNT"] == "2"
    pairs = {env["GIT_CONFIG_KEY_0"]: env["GIT_CONFIG_VALUE_0"], env["GIT_CONFIG_KEY_1"]: env["GIT_CONFIG_VALUE_1"]}
    assert pairs == {"maintenance.auto": "false", "gc.auto": "0"}


def test_quiet_preserves_existing_entries_and_appends():
    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader", "GIT_CONFIG_VALUE_0": "X"}
    cf._quiet_git_auto_maintenance(env)
    assert env["GIT_CONFIG_COUNT"] == "3"
    assert (env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]) == ("http.extraHeader", "X")
    assert {env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_KEY_2"]} == {"maintenance.auto", "gc.auto"}


def test_quiet_is_idempotent_and_keeps_user_value():
    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "gc.auto", "GIT_CONFIG_VALUE_0": "50"}
    cf._quiet_git_auto_maintenance(env)
    cf._quiet_git_auto_maintenance(env)
    assert env["GIT_CONFIG_COUNT"] == "2"
    assert env["GIT_CONFIG_VALUE_0"] == "50"          # 이미 있는 같은 키는 덮지 않음
    assert env["GIT_CONFIG_KEY_1"] == "maintenance.auto"


def test_quiet_leaves_malformed_count_untouched():
    env = {"GIT_CONFIG_COUNT": "abc"}
    cf._quiet_git_auto_maintenance(env)
    assert env == {"GIT_CONFIG_COUNT": "abc"}


@pytest.mark.skipif(not shutil.which("git"), reason="git 없음")
def test_child_git_sees_quiet_config(tmp_path):
    """실제 소비 경로: 시험이 띄운 git 자식이 설정을 읽는다 · 역검증: 헬퍼를 안 거친 환경이면 값이 없다."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_CONFIG_")}
    base.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def get(env, key):
        r = subprocess.run(["git", "-C", str(tmp_path), "config", "--get", key], env=env, capture_output=True, text=True)
        return r.stdout.strip()

    assert get(base, "maintenance.auto") == ""        # 역검증: 헬퍼 없으면 설정 없음
    quiet = dict(base)
    cf._quiet_git_auto_maintenance(quiet)
    assert get(quiet, "maintenance.auto") == "false"
    assert get(quiet, "gc.auto") == "0"


def test_session_env_already_quiet():
    """conftest 적재 시 현재 프로세스 환경에 적용되어 있다 (자식 git 이 상속)."""
    n = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    keys = {os.environ.get(f"GIT_CONFIG_KEY_{i}", "").lower() for i in range(n)}
    assert {"maintenance.auto", "gc.auto"} <= keys
