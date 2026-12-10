"""환경 변수 해석 정본 — Claude 설정 폴더 위치·숫자 설정 (순수 함수 · 쓰기 없음).

계정마다 CLAUDE_CONFIG_DIR 을 따로 쓰는 PC 에서 `~/.claude` 로 고정 계산하면 지금 계정의 대화 기록·기억·설정을 못 찾는다
(2026-12-10 실측: 이 계정 세션이 sessions.db 에 0건 · 실제 CLI 는 CLAUDE_CONFIG_DIR 의 사용자 설정을 씀)."""
from __future__ import annotations

import math
import os
from pathlib import Path


def config_dir() -> Path:
    """지금 계정의 설정 폴더 — 현재 세션 기록·설정처럼 «하나» 를 고를 때."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", "").strip() or Path.home() / ".claude")


def config_dirs() -> list:
    """지금 계정 폴더 먼저, 그다음 기본 폴더 (같으면 1개) — 기억·이력처럼 «함께 읽을» 때."""
    first, base = config_dir(), Path.home() / ".claude"
    same = os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(base))
    return [first] if same else [first, base]


def user_json() -> Path:
    """지금 계정의 사용자 범위 설정 파일(.claude.json · MCP 등록) — CLAUDE_CONFIG_DIR 을 쓰면 그 폴더 안, 아니면 홈 바로 아래.
    12-11 실측: 홈으로 고정해 읽어 두 번째 계정은 MCP 직접 실행 전환이 한 번도 안 됨 (서버당 npx 대기 node 약 75MB 상주)."""
    d = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return (Path(d) if d else Path.home()) / ".claude.json"


def env_num(name: str, default, lo, hi, cast=float):
    """숫자 환경 변수 — 빈 값·숫자 아님·NaN·Inf·범위 밖 = 기본값 (불러올 때 예외로 훅·판정 전체가 멈추지 않게 · ebd8c22f)."""
    try:
        v = float(os.environ.get(name, "").strip() or default)
        return cast(v) if math.isfinite(v) and lo <= v <= hi else default
    except (ValueError, TypeError, OverflowError):
        return default
