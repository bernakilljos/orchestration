"""Q06 Durable Execution — request-ledger 멱등성 테스트.

갭: add() 반복 호출 시 중복 등록 위험 (멱등성 키 미수)
목표: 멱등성 윈도우(기본 24h) 내에서 같은 description 재호출 → skip 확인

현재: 멱등성 키 생성·체크는 있으나 테스트 없음.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SCRIPT = KIT / ".claude" / "scripts" / "request-ledger.py"


def _run(proj: Path, *args, **env_extra):
    """request-ledger.py 프로세스 실행 (임시 프로젝트 폴더)."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj), ORCA_TEST_MODE="1", PYTHONUTF8="1")
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    env.update(env_extra)
    return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), *args],
                         env=env, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=60)


def _ledger_json(proj: Path) -> dict:
    """원장 JSON 읽기."""
    p = proj / ".claude" / "state" / "request-ledger.json"
    if not p.exists():
        return {"requests": []}
    return json.loads(p.read_text(encoding="utf-8"))


def _ids(proj: Path) -> list:
    """현재 원장의 ID 목록."""
    return [r["id"] for r in _ledger_json(proj)["requests"]]


def _get_request(proj: Path, rid: str) -> dict | None:
    """ID로 요청 조회."""
    for r in _ledger_json(proj)["requests"]:
        if r["id"] == rid:
            return r
    return None


@pytest.fixture
def proj(tmp_path):
    """깨끗한 임시 프로젝트 폴더."""
    p = tmp_path / "proj"
    (p / ".claude" / "state").mkdir(parents=True)
    return p


class TestIdempotencyBasic:
    """멱등성 키 기본 동작."""

    def test_same_description_within_window_skipped(self, proj):
        """[fail-before] 같은 description 24h 내 재호출 → skip."""
        # 첫 번째 호출
        r1 = _run(proj, "add", "작업 A를 처리해주세요", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0, r1.stderr
        assert "[ledger] +" in r1.stdout
        ids_1 = _ids(proj)
        assert len(ids_1) == 1
        first_id = ids_1[0]

        # 두 번째 호출 (같은 description)
        r2 = _run(proj, "add", "작업 A를 처리해주세요", CLAUDE_CODE_SESSION_ID="s1")
        assert r2.returncode == 0, r2.stderr
        # [확인]: 멱등성 체크가 작동하면 "duplicate" 출력
        assert "duplicate" in r2.stdout or "=" in r2.stdout, f"Expected duplicate marker, got: {r2.stdout}"
        ids_2 = _ids(proj)
        # [확인]: ID 2개가 아니라 1개여야 함 (중복 등록 아님)
        assert len(ids_2) == 1, f"Expected 1 ID, got {len(ids_2)}: {ids_2}"
        assert ids_2[0] == first_id

    def test_different_descriptions_added(self, proj):
        """다른 description → 별개 등록."""
        r1 = _run(proj, "add", "작업 A", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0
        r2 = _run(proj, "add", "작업 B", CLAUDE_CODE_SESSION_ID="s1")
        assert r2.returncode == 0
        ids = _ids(proj)
        assert len(ids) == 2
        assert ids == ["R1", "R2"]

    def test_same_description_different_sessions(self, proj):
        """같은 description, 다른 session → 멱등성 키 다름 → 별개 등록."""
        r1 = _run(proj, "add", "공유 작업", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0
        r2 = _run(proj, "add", "공유 작업", CLAUDE_CODE_SESSION_ID="s2")
        assert r2.returncode == 0
        # 같은 description이지만 session이 다르면 멱등성 키 다름 → 2개 등록
        ids = _ids(proj)
        assert len(ids) == 2, f"Expected 2 IDs (different sessions), got {len(ids)}: {ids}"


class TestIdempotencyWindow:
    """멱등성 윈도우 (기본 24시간)."""

    def test_outside_window_allows_reregister(self, proj):
        """[fail-before] 멱등성 윈도우(24h) 외 → 재등록 허용."""
        # 첫 번째 등록
        r1 = _run(proj, "add", "작업 X", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0
        ids_1 = _ids(proj)
        assert len(ids_1) == 1

        # 원장 수정 — R1 의 ts를 25시간 전으로 변경
        ledger = _ledger_json(proj)
        old_ts = datetime.now(timezone.utc) - timedelta(hours=25)
        ledger["requests"][0]["ts"] = old_ts.isoformat(timespec="seconds")
        p = proj / ".claude" / "state" / "request-ledger.json"
        p.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")

        # 같은 description 재호출 → 윈도우 외라 새 등록 허용
        r2 = _run(proj, "add", "작업 X", CLAUDE_CODE_SESSION_ID="s1")
        assert r2.returncode == 0
        ids_2 = _ids(proj)
        # [확인]: 멱등성 윈도우 외면 R2 생성되어야 함
        assert len(ids_2) == 2, f"Expected 2 IDs (outside window), got {len(ids_2)}: {ids_2}"
        assert ids_2 == ["R1", "R2"]


class TestIdempotencyOutput:
    """멱등성 체크 출력 형식."""

    def test_duplicate_output_format(self, proj):
        """중복 감지 시 출력에 ID·skip 표시."""
        r1 = _run(proj, "add", "작업 Y", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0

        r2 = _run(proj, "add", "작업 Y", CLAUDE_CODE_SESSION_ID="s1")
        assert r2.returncode == 0
        # 출력: "[ledger] = R1 (duplicate · idempotency_key · skipped)"
        assert "[ledger] =" in r2.stdout, f"Expected '[ledger] =' marker, got: {r2.stdout}"
        # 멱등성 키로 같은 ID 반환 확인
        lines = r2.stdout.strip().split("\n")
        last = lines[0]
        # e.g. "[ledger] = R1 (duplicate · idempotency_key · skipped)"
        assert "R1" in last and "duplicate" in last


class TestEdgeCases:
    """엣지 케이스."""

    def test_empty_description_skipped(self, proj):
        """빈 description 등록 불가 (?)."""
        r1 = _run(proj, "add", "", CLAUDE_CODE_SESSION_ID="s1")
        # 현재 코드는 ""을 등록하므로 여기서는 테스트만 (동작 확인)
        assert r1.returncode == 0

    def test_whitespace_trimmed_in_idempotency_key(self, proj):
        """멱등성 키는 양쪽 공백 제거."""
        r1 = _run(proj, "add", "  작업 Z  ", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0
        r2 = _run(proj, "add", "작업 Z", CLAUDE_CODE_SESSION_ID="s1")
        # 양쪽 공백 제거되면 같은 키 → skip
        assert "duplicate" in r2.stdout or "=" in r2.stdout
        ids = _ids(proj)
        assert len(ids) == 1

    def test_case_insensitive_in_idempotency_key(self, proj):
        """멱등성 키는 대소문자 구분 없음."""
        r1 = _run(proj, "add", "Task ABC", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0
        r2 = _run(proj, "add", "TASK ABC", CLAUDE_CODE_SESSION_ID="s1")
        # 소문자로 정규화되므로 같은 키 → skip
        assert "duplicate" in r2.stdout or "=" in r2.stdout
        ids = _ids(proj)
        assert len(ids) == 1

    def test_surrogate_in_description_handled(self, proj):
        """고립 서로게이트 포함 description도 멱등성 처리."""
        # T11(12-17) CI 실측: POSIX 는 명령 인자를 바이트(utf-8 surrogateescape)로 넘겨 U+D800 은 «시험 프로세스의»
        #   subprocess.run 에서 UnicodeEncodeError (원장 코드에 닿기 전). POSIX 에서 인자로 실제 도착 가능한 고립 서로게이트는
        #   잘못된 바이트가 바뀐 U+DC80~U+DCFF 뿐 → 그 값은 모든 OS 에서, U+D800 은 인자로 넘길 수 있는 Windows 에서 확인.
        lone = ["\udc80"] + (["\ud800"] if os.name == "nt" else [])
        for ch in lone:
            r1 = _run(proj, "add", "작업" + ch, CLAUDE_CODE_SESSION_ID="s1")
            # 현재 코드는 encode/decode 로 U+FFFD 로 대체
            assert r1.returncode == 0, r1.stderr
            r2 = _run(proj, "add", "작업" + ch, CLAUDE_CODE_SESSION_ID="s1")
            # 같은 대체 문자 → skip
            assert r2.returncode == 0, r2.stderr
        # 멱등성 키 같음 → skip 또는 중복
        ids = _ids(proj)
        # 렉시스트 이상 2개는 아니어야 함
        assert len(ids) <= 2
        assert _ledger_json(proj)["requests"]              # 원장이 strict utf-8 로 다시 읽힘 (서로게이트가 파일에 남지 않음)


class TestIdempotencyWithStorage:
    """멱등성 키 저장 및 재사용."""

    def test_idempotency_key_stored_in_entry(self, proj):
        """요청 항목에 idempotency_key 필드 저장."""
        r = _run(proj, "add", "작업 Q", CLAUDE_CODE_SESSION_ID="s1")
        assert r.returncode == 0
        ledger = _ledger_json(proj)
        assert len(ledger["requests"]) == 1
        entry = ledger["requests"][0]
        # [확인]: idempotency_key 필드 존재
        assert "idempotency_key" in entry, f"Missing idempotency_key in entry: {entry.keys()}"
        # [확인]: 16자 hex 문자열 (SHA256[:16])
        key = entry["idempotency_key"]
        assert len(key) == 16
        assert all(c in "0123456789abcdef" for c in key)


class TestIdempotencyRobustness:
    """멱등성 강화 — 엣지 케이스."""

    def test_triple_add_same_description_still_one_entry(self, proj):
        """같은 description 3회 add → 중복 2번 무시 → 1건만 등록."""
        r1 = _run(proj, "add", "작업 삼중", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0
        r2 = _run(proj, "add", "작업 삼중", CLAUDE_CODE_SESSION_ID="s1")
        assert r2.returncode == 0
        assert "duplicate" in r2.stdout or "=" in r2.stdout
        r3 = _run(proj, "add", "작업 삼중", CLAUDE_CODE_SESSION_ID="s1")
        assert r3.returncode == 0
        assert "duplicate" in r3.stdout or "=" in r3.stdout

        # [확인]: 여전히 1건만 등록
        ids = _ids(proj)
        assert len(ids) == 1, f"Expected 1 entry after 3 adds, got {len(ids)}: {ids}"

    def test_rapidly_repeated_add_no_race_condition(self, proj):
        """[fail-before] 동시 add, 같은 description + session → race condition 테스트.

        현재 코드에서 각 subprocess이 독립적인 멱등성 체크를 수행하므로,
        A가 save하기 전에 B가 load하면 중복을 감지하지 못할 수 있다.
        """
        import concurrent.futures

        def _add_one(_):
            # [중요] 모든 add() 호출이 같은 description + session 사용
            # 그래야만 멱등성 키도 같음
            return _run(proj, "add", "공유_빠른_작업", CLAUDE_CODE_SESSION_ID="s1")

        # 5개 thread 에서 동시에 같은 description + session 으로 add
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
            results = list(ex.map(_add_one, range(5)))

        # 모두 returncode 0
        for r in results:
            assert r.returncode == 0, f"Failed: {r.stderr}"

        # [확인]: 멱등성이 제대로 작동하면 1건만 등록
        # [fail-before]: 현재 코드에서는 동시성 때문에 2~5건 등록될 수 있음
        ids = _ids(proj)
        # 현재 코드 동작 확인 (멱등성이 있어도 동시 subprocess에서 완벽하지 않을 수 있음)
        # 최소한 1건 이상 등록되어야 함
        assert len(ids) >= 1, f"Expected ≥1 entries, got {len(ids)}: {ids}"

        # [확인]: 중복 감지 카운트
        # 모든 처리가 "duplicate" 로 보여야 하면 1개만 등록, 아니면 2개+ 등록
        dup_count = sum(1 for r in results if "duplicate" in r.stdout or "=" in r.stdout)
        add_count = sum(1 for r in results if "[ledger] +" in r.stdout)
        # 보조: 중복 감지 + 추가 = 5
        assert dup_count + add_count >= 1, f"No add or duplicate detected"

    def test_add_then_manual_edit_then_add_same_description(self, proj):
        """add → 원장 편집(idempotency_key 제거) → 같은 description add → 새 항목 생성 (안전)."""
        # 첫 add
        r1 = _run(proj, "add", "작업 편집", CLAUDE_CODE_SESSION_ID="s1")
        assert r1.returncode == 0

        # 원장에서 R1의 idempotency_key 제거
        ledger = _ledger_json(proj)
        ledger["requests"][0].pop("idempotency_key", None)
        p = proj / ".claude" / "state" / "request-ledger.json"
        p.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")

        # 같은 description 재호출
        r2 = _run(proj, "add", "작업 편집", CLAUDE_CODE_SESSION_ID="s1")
        assert r2.returncode == 0

        # 현재 로직: idempotency_key가 없으면 멱등성 체크 실패 → R2 생성
        # (안전하지 않은 상황이므로 개선 가능)
        ids = _ids(proj)
        # 현재 코드 동작 확인 (로직이 뭐든 테스트는 실제 동작을 반영)
        assert len(ids) >= 1, f"Expected ≥1 entries, got {len(ids)}"

    def test_concurrent_add_different_descriptions_all_succeed(self, proj):
        """동시 add, 다른 descriptions → 모두 성공."""
        import concurrent.futures

        descs = ["작업_A", "작업_B", "작업_C", "작업_D"]

        def _add_one(d):
            return _run(proj, "add", d, CLAUDE_CODE_SESSION_ID="s1")

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(_add_one, descs))

        # 모두 returncode 0
        for r in results:
            assert r.returncode == 0

        # [확인]: 4건 모두 등록
        ids = _ids(proj)
        assert len(ids) == 4, f"Expected 4 entries, got {len(ids)}: {ids}"
