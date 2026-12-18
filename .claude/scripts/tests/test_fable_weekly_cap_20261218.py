"""Fable 계열 주간 비중 상한 (계정 단위 · lib/fable_cap.py · route.py --fable) — R375 긴급 설계 2026-12-18.
실제 route.py CLI · 격리 프로젝트·격리 계정(CLAUDE_CONFIG_DIR) · 유료 호출 0."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
F52, F51, MYTHOS, OPUS = "claude-fable-5-2", "claude-fable-5-1", "claude-mythos-5-1", "claude-opus-5-5"


class Kit:
    def __init__(self, root: Path, name: str, account: Path):
        self.t = root / name
        s = self.t / ".claude" / "scripts"
        shutil.copytree(SCRIPTS / "lib", s / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(SCRIPTS / "route.py", s / "route.py")
        (self.t / ".claude" / "state").mkdir(parents=True)
        shutil.copytree(SCRIPTS.parent / "config", self.t / ".claude" / "config")
        self.env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.t), "ORCHESTRATION_ROOT": str(self.t),
                    "CLAUDE_CONFIG_DIR": str(account), "USAGE_RATE_CACHE": str(account / "state" / "rate-limits.json")}
        self.env.pop("FABLE_WEEKLY_CAP_PCT", None)
        self.env.pop("FABLE_LEDGER_DB", None)
        self.script = s / "route.py"
        assert self.run("--set-daily-limit", "10").returncode == 0
        self.db = self.t / ".claude" / "state" / "orca.db"

    def run(self, *a, env=None):
        return subprocess.run([sys.executable, "-X", "utf8", str(self.script), *a], env={**self.env, **(env or {})},
                              cwd=self.t, capture_output=True, text=True, encoding="utf-8", timeout=90)

    def add(self, cost, model, ago=60, tokens=0, task_id="t"):
        c = sqlite3.connect(self.db)
        c.execute("INSERT INTO metrics(task_id,ai,model_id,tokens_in,tokens_out,cost_usd,latency_ms,success,recorded_at) "
                  "VALUES(?,?,?,?,?,?,1,1,?)", (task_id, "claude-agent:x", model, tokens, 0, cost, int(time.time()) - ago))
        c.commit()
        c.close()

    def reserve(self, rid, est=0.01, model=F52, env=None):
        r = self.run("--fable", "reserve", "--request-id", rid, "--model", model, "--est-usd", str(est), env=env) if est is not None \
            else self.run("--fable", "reserve", "--request-id", rid, "--model", model, env=env)
        return r.returncode, json.loads(r.stdout)


@pytest.fixture
def acct(tmp_path):
    a = tmp_path / "acct-a"
    (a / "state").mkdir(parents=True)
    return a


@pytest.fixture
def kit(tmp_path, acct):
    return Kit(tmp_path, "proj1", acct)


def seed_share(k, fable, other):
    k.add(fable, F52)
    k.add(other, OPUS)


def test_boundaries_49_9_50_50_1(tmp_path):
    for fable, other, want_ok in ((49.9, 50.1, True), (50.0, 50.0, False), (50.1, 49.9, False)):
        a = tmp_path / f"a{fable}"
        (a / "state").mkdir(parents=True)
        k = Kit(tmp_path, f"p{fable}", a)
        seed_share(k, fable, other)
        rc, v = k.reserve("r1", est=0.001)
        assert (rc == 0) is want_ok and v["ok"] is want_ok, (fable, v)
        assert v["cap_pct"] == 50 and v["policy_version"] and v["window_basis"] and v["scope"] == "account"
        if not want_ok:
            assert "CAP" in v["reason"] and v["fallback"]            # 대체 모델 안내


def test_aliases_are_summed_across_fable_family(kit):
    kit.add(3.0, F52)
    kit.add(3.0, F51)
    kit.add(4.0, OPUS)                                                # fable 6 / 10 = 60%  (id 별로 보면 각 30%)
    rc, v = kit.reserve("r1")
    assert rc == 1 and v["share_pct"] == 60.0 and "CAP" in v["reason"], v
    kit.add(0.0, MYTHOS)
    assert kit.reserve("r2", model=MYTHOS)[0] == 1                    # 별칭(mythos)도 같은 계열


def test_cap_60_only_when_explicitly_set_and_default_never_rises(kit):
    seed_share(kit, 55.0, 45.0)
    assert kit.reserve("r1")[0] == 1                                  # 기본 50 은 코드가 올리지 않는다
    rc, v = kit.reserve("r2", env={"FABLE_WEEKLY_CAP_PCT": "60"})
    assert rc == 0 and v["cap_pct"] == 60 and "env-override" in v["policy_version"], v


def test_two_projects_reserve_concurrently_only_one_fits(tmp_path, acct):
    a, b = Kit(tmp_path, "pa", acct), Kit(tmp_path, "pb", acct)
    a.add(40.0, F52)
    a.add(60.0, OPUS)                                                 # 비중 40% · 예약 15 하나는 47.8% · 둘이면 53.8%
    with ThreadPoolExecutor(2) as ex:
        fa = ex.submit(a.reserve, "ra", 15.0)
        fb = ex.submit(b.reserve, "rb", 15.0)
        res = [fa.result(), fb.result()]
    assert sorted(rc for rc, _ in res) == [0, 1], res
    c = sqlite3.connect(acct / "state" / "fable-weekly.db")
    assert c.execute("SELECT COUNT(*) FROM reservation WHERE status='open'").fetchone()[0] == 1   # 예약은 정확히 1건만 남음
    c.close()


def test_accounts_are_separate(tmp_path, acct):
    hot = Kit(tmp_path, "p1", acct)
    seed_share(hot, 80.0, 20.0)
    assert hot.reserve("r1")[0] == 1
    other_acct = tmp_path / "acct-b"
    (other_acct / "state").mkdir(parents=True)
    cool = Kit(tmp_path, "p2", other_acct)
    seed_share(cool, 10.0, 90.0)
    assert cool.reserve("r1")[0] == 0                                 # 다른 계정의 사용은 합산하지 않는다


def test_unknown_cost_holds_but_zero_token_null_does_not(kit):
    seed_share(kit, 10.0, 90.0)
    kit.add(None, F52, tokens=0)                                      # 아무것도 안 쓴 NULL = 불명 아님
    assert kit.reserve("r1")[0] == 0
    kit.add(None, F52, tokens=900000)                                 # 토큰은 썼는데 비용 NULL = 불명
    rc, v = kit.reserve("r2")
    assert rc == 1 and "UNKNOWN" in v["reason"] and v["unknown_events"] == 1, v


def test_missing_estimate_and_empty_denominator_hold(kit):
    rc, v = kit.reserve("r0", est=None)
    assert rc == 1 and "UNKNOWN" in v["reason"]                        # 분모 0
    seed_share(kit, 10.0, 90.0)
    rc, v = kit.reserve("r1", est=None)
    assert rc == 1 and "추정 비용" in v["reason"], v


def test_stale_ledger_holds_in_check_and_reserve_refreshes(kit, acct):
    seed_share(kit, 10.0, 90.0)
    kit.run("--set-daily-limit", "1000")                              # 종전 일 USD 게이트는 이 시험의 대상이 아님
    assert kit.reserve("r1")[0] == 0
    ledger = acct / "state" / "fable-weekly.db"
    c = sqlite3.connect(ledger)
    c.execute("UPDATE meta SET v=? WHERE k='last_sync'", (str(time.time() - 7 * 3600),))
    c.commit()
    c.close()
    r = kit.run("--check", F52)
    assert r.returncode == 1 and "weekly_ok=0" in r.stdout and "STALE" in r.stdout, r.stdout
    assert kit.reserve("r2")[0] == 0                                  # reserve 가 동기화 → 다시 통과
    assert kit.run("--check", F52).returncode == 0


def test_window_reset_drops_old_usage(kit, acct):
    kit.add(80.0, F52, ago=3 * 86400)
    kit.add(20.0, OPUS, ago=3 * 86400)
    kit.add(5.0, OPUS)
    rc_file = acct / "state" / "rate-limits.json"
    rc_file.write_text(json.dumps({"rate_limits": {"seven_day": {"used_percentage": 1, "resets_at": time.time() + 86400}}}), encoding="utf-8")
    assert kit.reserve("r1")[0] == 1                                  # 리셋 1일 뒤 = 창이 6일 전부터 → 3일 전 사용 포함
    rc_file.write_text(json.dumps({"rate_limits": {"seven_day": {"used_percentage": 1, "resets_at": time.time() + 5 * 86400}}}), encoding="utf-8")
    rc, v = kit.reserve("r2")                                         # 리셋 5일 뒤 = 창이 2일 전부터 → 3일 전 사용 제외
    assert rc == 0 and v["window_basis"].startswith("plan_reset"), v


def test_kill_and_retry_same_request_is_not_double_counted(kit, acct):
    seed_share(kit, 30.0, 70.0)
    rc, v1 = kit.reserve("r1", est=10.0)
    assert rc == 0
    c = sqlite3.connect(acct / "state" / "fable-weekly.db")             # 호출 중 강제 종료 = 예약 만료, 정산 없음
    c.execute("UPDATE reservation SET expires=?", (time.time() - 10,))
    c.commit()
    c.close()
    rc, v2 = kit.reserve("r1", est=10.0)                              # 재시도 = 같은 예약
    assert rc == 0 and v2["reused"] is True and v2["fable_usd"] == v1["fable_usd"] + 10.0, (v1, v2)
    c = sqlite3.connect(acct / "state" / "fable-weekly.db")
    assert c.execute("SELECT COUNT(*) FROM reservation").fetchone()[0] == 1
    c.close()


def test_settle_is_idempotent_and_corrects_not_sums(kit, acct):
    seed_share(kit, 10.0, 90.0)
    kit.reserve("r1", est=5.0)
    for _ in range(3):                                                # 중복 이벤트
        assert kit.run("--fable", "settle", "--request-id", "r1", "--usd", "2.0").returncode == 0
    v = json.loads(kit.run("--fable", "status").stdout)
    assert v["fable_usd"] == 12.0, v                                  # 10 + 2 (3번 정산해도 2 한 번)
    assert kit.run("--fable", "settle", "--request-id", "r1", "--usd", "3.0").returncode == 0
    assert json.loads(kit.run("--fable", "status").stdout)["fable_usd"] == 13.0       # 교정 = 덮어씀
    kit.add(3.0, F52, task_id="r1")                                   # 같은 호출이 metrics 로도 남으면 metrics 가 정본
    kit.reserve("r9", est=0.01)                                       # sync 유발
    kit.run("--fable", "release", "--request-id", "r9")
    assert json.loads(kit.run("--fable", "status").stdout)["fable_usd"] == 13.0       # 13 유지(이중 X) — sync 반영 뒤
    kit.reserve("r4", est=0.5)
    assert kit.run("--fable", "settle", "--request-id", "r4").returncode == 0           # 비용 불명으로 정산 (metrics 에 없는 호출)
    rc, v = kit.reserve("r3")
    assert rc == 1 and "UNKNOWN" in v["reason"], v


def test_check_reflects_weekly_and_normal_fallback_unchanged(kit):
    r = kit.run("--check", F52)                                       # 원장 없음 = 미측정 표기(통과) · 일 한도 계약 그대로
    assert r.returncode == 0 and "weekly=NOT_MEASURED" in r.stderr and "weekly" not in r.stdout, r.stdout
    assert kit.run("--check", OPUS).stdout.strip() == "quota_ok=1 budget_ok=1"          # 일반 모델 영향 없음
    seed_share(kit, 70.0, 30.0)
    kit.reserve("rx", est=0.001)                                      # 원장 생성·동기화 (보류됨)
    r = kit.run("--check", F52)
    assert r.returncode == 1 and "weekly_ok=0" in r.stdout and "fallback=claude-opus-5-5" in r.stdout, r.stdout
    assert kit.run("--check", OPUS).returncode == 0


def test_daily_usd_limit_not_mixed_in(kit):
    seed_share(kit, 10.0, 90.0)
    c = sqlite3.connect(kit.db)
    c.execute("UPDATE budget SET daily_limit_usd=NULL")
    c.commit()
    c.close()
    assert kit.reserve("r1")[0] == 0                                  # 일 한도 NULL 이어도 주간 비중으로 판정
    kit.run("--set-daily-limit", "0.5")
    assert kit.reserve("r2")[0] == 0                                  # 일 USD 값은 주간 판정에 영향 없음
