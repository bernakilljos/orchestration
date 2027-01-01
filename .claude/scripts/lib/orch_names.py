"""ORCH 명칭 정본 맵 + 레거시(ORCA) alias adapter — 단일 출처 (R375 명칭 단일화 · 2026-12-18 사용자 확정).

정본: 표기 ORCH · 접두 orch · 환경변수 ORCH_ · (목표) DB orch.db · 전역 큐 ~/.claude/orch/
레거시: ORCA_* 환경변수 · orca.db · ~/.claude/orca — 이행 중에만 이 파일 한 곳에서 연결한다.
  - 환경변수: ORCH_X 가 있으면 그 값 · 없을 때만 ORCA_X · 둘 다 있고 값이 다르면 ORCH 우선 + 진단 1줄
  - 물리 이름(DB 파일·전역 큐 폴더·활성 표시 파일)은 아직 레거시 이름 그대로다. 실제 전환은 승인 단계 (e)
    (writer 정지 확인 · SQLite 백업 API · WAL/SHM 일관성 · rollback) 에서 PHYSICAL 한 줄만 바꾼다.
    그 전에 다른 파일이 새 이름으로 DB·큐를 따로 만들면 기록이 둘로 갈린다 → 경로는 반드시 이 모듈로 얻는다.
레거시 alias 를 새로 정의·추가하는 곳은 이 파일뿐이다 (tests/test_orch_names_20261218.py 가 그 밖의 새 사용을 막는다).
표준 라이브러리만 사용 (Broker·복사 설치본에서 lib 폴더째 그대로 동작).

usage: python orch_names.py doctor     # 이 환경에서 아직 쓰이는 레거시 환경변수·충돌 (JSON)
       python orch_names.py map        # 정본 ↔ 레거시 이름 맵 (JSON)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

PRODUCT = "orch"
DISPLAY = "ORCH"
ENV_PREFIX = "ORCH_"
LEGACY_ENV_PREFIX = "ORCA_"          # 이행용 alias 정의는 여기 한 곳

# 물리 이름: current = 지금 디스크에 있는 이름(writer·구버전 워커와 공유) · target = 승인 단계 (e) 뒤 이름
PHYSICAL: Dict[str, Dict[str, str]] = {
    "state_db":      {"current": "orca.db",                   "target": "orch.db"},
    "global_queue":  {"current": "orca",                      "target": "orch"},
    "enabled_flag":  {"current": "orca-enabled",              "target": "orch-enabled"},
    "stopped_flag":  {"current": "orca-stopped",              "target": "orch-stopped"},
    "workers_config": {"current": "orca-workers-config.json", "target": "orch-workers-config.json"},
    "mcp_dir":       {"current": "orca-mcp",                  "target": "orch-mcp"},
}

# 이번 묶음에서 ORCH_ 정본으로 전환한 환경변수 (읽기는 전부 env_get 경유 · 접미사만 적는다)
ENV_MIGRATED = (
    "HOOK_DB_TIMEOUT", "SPOOL_DRAIN_SEC", "DAG_MEM_WAIT_SEC", "BROKER_INBOX", "BROKER_DEV",
    "MEM_CONSTRAINED_PERCENT", "MAX_COMMIT_PERCENT", "MEM_RESUME_PERCENT", "MIN_COMMIT_FREE_GB",
    "MIN_PHYS_FREE_GB", "TASK_EST_GB", "ESTIMATE_MARGIN", "AGENT_MAX_PARALLEL", "MEM_CONSTRAINED_PARALLEL",
    "MEM_STATE_TTL_SEC", "MEM_MIN_HOLD_SEC", "MEM_ADMISSION_STATE", "MEM_RESERVATIONS",
    "MEM_RESERVATION_TTL_SEC", "ROUTE_UNVERIFIED_MAX_TOKENS", "MCP_DIR",
    # 2026-12-20 R375 3490ba71: 게이트 메모리·분할 조정값 (independent_verifier 정본 읽기)
    "GATE_PHYS_FREE_GB", "GATE_MEM_FREE_GB", "GATE_MEM_MIN_GB", "GATE_MEM_MARGIN_X", "GATE_MEM_MARGIN_GB",
    "GATE_CHUNKS", "GATE_CHUNK_PHYS_MIN_GB",
    # 2026-12-20 R375 3490ba71 2차: 게이트 메모리 대기 상한·절대 여유 판정
    "GATE_MEM_WAIT_SEC", "GATE_MEM_ABSOLUTE", "GATE_WORKERS",
    "IMPACT_INDEX",   # 2026-12-21 R375 3490ba71 4차: 영향 선택 방식 (0/shadow/1)
    # 2026-12-22 R375 9bb9e8c3: 부모→자식 내부 통로·원장 시험 가드 (쓰는 쪽·읽는 쪽 같은 판에서 함께 전환 · 지문 제외는 gate_env_inputs)
    "GATE_TIMING_TESTS", "BATCH_OUTCOMES", "BATCH_PLANNED", "BATCH_STATUS", "PSF", "TEST_MODE",
)

# 아직 레거시 이름으로 직접 읽는 환경변수 (다음 묶음 · 읽는 파일이 다른 작업과 겹쳐 이번에 손대지 않음).
# 이 목록은 줄어들기만 한다 — 새 ORCA_ 이름을 여기에 추가하지 않는다.
ENV_PENDING: tuple = ()   # 12-22 9bb9e8c3: 6개 전부 ENV_MIGRATED 로 이동 (빈 목록 유지 · 다시 늘리지 않음)

_diag_seen: set = set()
_conflicts: Dict[str, Dict[str, str]] = {}


def _suffix(name: str) -> str:
    for p in (ENV_PREFIX, LEGACY_ENV_PREFIX):
        if name.startswith(p):
            return name[len(p):]
    return name


def env_name(name: str) -> str:
    """정본 환경변수 이름 (ORCH_X). 'X'·'ORCH_X'·레거시 이름 어느 것을 줘도 같다."""
    return ENV_PREFIX + _suffix(name)


def legacy_env_name(name: str) -> str:
    return LEGACY_ENV_PREFIX + _suffix(name)


def env_lookup(name: str, environ: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """{'value','source','name','conflict'} — source = canonical | legacy | None(둘 다 없음)."""
    env = os.environ if environ is None else environ
    new, old = env_name(name), legacy_env_name(name)
    has_new, has_old = new in env, old in env
    if has_new:
        conflict = bool(has_old and env[old] != env[new])
        if conflict:
            _conflicts[new] = {"canonical": new, "legacy": old, "used": "canonical"}
            if new not in _diag_seen:
                _diag_seen.add(new)
                try:
                    sys.stderr.write(f"[orch-names] {new} 와 {old} 값이 다릅니다 — {new} 사용 ({old} 를 지우세요)\n")
                except Exception:
                    pass
        return {"value": env[new], "source": "canonical", "name": new, "conflict": conflict}
    if has_old:
        return {"value": env[old], "source": "legacy", "name": old, "conflict": False}
    return {"value": None, "source": None, "name": new, "conflict": False}


def env_get(name: str, default: Any = None, environ: Optional[Mapping[str, str]] = None) -> Any:
    """os.environ.get 대체 — ORCH_X 우선 · 없을 때만 레거시 · 둘 다 없으면 default."""
    r = env_lookup(name, environ)
    return default if r["source"] is None else r["value"]


def env_conflicts() -> List[Dict[str, str]]:
    """이 프로세스에서 읽은 것 중 신·구 값이 달랐던 이름."""
    return list(_conflicts.values())


def legacy_env_in_use(environ: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
    """환경에 남아 있는 레거시 환경변수 — alias 제거 시점 판단용 (값은 내보내지 않는다)."""
    env = os.environ if environ is None else environ
    out = []
    for k in sorted(env):
        if not k.startswith(LEGACY_ENV_PREFIX):
            continue
        suf = _suffix(k)
        new = env_name(k)
        out.append({"legacy": k, "canonical": new, "canonical_set": new in env,
                    "conflict": new in env and env[new] != env[k],
                    "state": "migrated" if suf in ENV_MIGRATED else ("pending" if suf in ENV_PENDING else "unknown")})
    return out


# ── 물리 경로 (전환 = 승인 단계 (e) · 그 전에는 current 이름만 돌려준다) ──────────────
def physical_name(key: str) -> str:
    return PHYSICAL[key]["current"]


def state_db_filename() -> str:
    return physical_name("state_db")


def state_db_path(project_root) -> Path:
    """<root>/.claude/state/<DB 파일> — 폴더를 만들지 않는다 (만드는 쪽은 state_db.get_db_path)."""
    return Path(project_root) / ".claude" / "state" / state_db_filename()


def isolated_root(default) -> Path:
    """훅이 부르는 기록기의 기준 폴더 — CLAUDE_PROJECT_DIR 와 ORCHESTRATION_ROOT 가 같은 폴더면(통째로 격리한 실행) 그 폴더, 아니면 default.
    2027-01-01: 격리 지정을 무시하고 스크립트 위치의 운영 DB 에 가짜 사용자 지시를 남긴 사고. 하나만 지정된 경우(복사본을 그 자리에서 실행)는 종전대로 둔다."""
    a, b = os.environ.get("ORCHESTRATION_ROOT"), os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(a) if a and b and Path(a) == Path(b) else Path(default)


def global_queue_root(home=None) -> Path:
    """전역 큐 폴더 (~/.claude/<이름>) — 만들지 않는다."""
    return Path(home) / ".claude" / physical_name("global_queue") if home else Path.home() / ".claude" / physical_name("global_queue")


def mcp_dir_name() -> str:
    return physical_name("mcp_dir")


def name_map() -> Dict[str, Any]:
    return {"product": PRODUCT, "display": DISPLAY, "env_prefix": ENV_PREFIX, "legacy_env_prefix": LEGACY_ENV_PREFIX,
            "env_migrated": [{"canonical": env_name(s), "legacy": legacy_env_name(s)} for s in ENV_MIGRATED],
            "env_pending": [{"canonical": env_name(s), "legacy": legacy_env_name(s)} for s in ENV_PENDING],
            "physical": PHYSICAL}


def _main(argv: List[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "map"
    if cmd == "doctor":
        used = legacy_env_in_use()
        print(json.dumps({"legacy_env_in_use": used, "count": len(used),
                          "conflicts": [u for u in used if u["conflict"]]}, ensure_ascii=False, indent=2))
        return 0
    if cmd == "map":
        print(json.dumps(name_map(), ensure_ascii=False, indent=2))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
