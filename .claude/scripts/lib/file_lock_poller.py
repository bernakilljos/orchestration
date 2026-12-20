"""file_lock_poller.py — 파일 잠금 / 외부 의존 fail 시 자동 폴링 라이브러리

룰: .claude/rules/best-practices.md § 멈춤 방지
     feedback_no_user_stop.md

사용:
    from file_lock_poller import wait_unlock, exp_backoff, install_tool_if_missing
    wait_unlock(path, max_sec=60, interval=2)
    exp_backoff(max_retries=4, fn=lambda: my_call())
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")


def wait_unlock(path: Path | str, max_sec: int = 60, interval: int = 2) -> bool:
    """파일 잠금 해제까지 폴링. 반환: True=풀림 / False=timeout."""
    p = Path(path)
    test = p.with_suffix(p.suffix + ".lock-test")
    # R375 ef8dbc6f (12-20 재현): 종전 ① 잠금이 아닌 OSError(파일 없음 등)도 잠김으로 보고 max_sec 를 다 기다림
    #   ② 이름 바꾸기 확인에서 원복 rename 이 실패하면 예외를 삼켜 원본이 «.lock-test» 이름으로 남은 채 False (원본 소실처럼 보임)
    #   → 공유 위반(PermissionError)만 기다리고 · 원복 실패는 짧게 다시 원복 · 끝내 실패하면 남은 경로를 알리고 실패
    if not p.exists() and test.exists():
        if not _restore(test, p):
            return False
    elapsed = 0
    while elapsed < max_sec:
        if not p.exists():
            return True                      # 없는 파일 = 잠금 없음 (기다릴 대상 아님)
        try:
            p.rename(test)                   # rename trick — Windows 파일 잠금 감지
        except PermissionError:
            if elapsed == 0:
                print(f"[WAIT] {p.name} 잠김 — {max_sec}초 폴링", file=sys.stderr)
            time.sleep(interval)
            elapsed += interval
            continue
        except OSError as e:                 # 공유 위반이 아닌 실패 = 기다려도 안 풀림
            print(f"[FAIL] {p.name} 잠금 확인 불가 ({type(e).__name__}: {e})", file=sys.stderr)
            return False
        return _restore(test, p)
    print(f"[FAIL] {p.name} 잠금 안 풀림 ({max_sec}초)", file=sys.stderr)
    return False


def _restore(test: Path, p: Path, tries: int = 25, gap: float = 0.2) -> bool:
    """확인용으로 옮긴 파일을 원래 이름으로 되돌림 (공유 위반이면 짧게 재시도 · 끝내 실패 = 남은 경로 안내 후 False)."""
    for i in range(tries):
        try:
            test.rename(p)
            return True
        except PermissionError:
            if i < tries - 1:
                time.sleep(gap)
        except OSError:
            break
    print(f"[FAIL] 원래 이름으로 되돌리지 못함 — 파일이 {test} 에 남아 있음", file=sys.stderr)
    return False


def exp_backoff(fn: Callable[[], T], max_retries: int = 4, base_delay: float = 2.0) -> T | None:
    """지수 backoff retry. fn() 가 Exception 던지면 재시도. 반환: 마지막 결과 또는 None."""
    delay = base_delay
    last_exc = None
    for i in range(max_retries):
        try:
            return fn()
        except Exception as e:
            last_exc = e
            if i < max_retries - 1:
                print(f"[RETRY {i+1}/{max_retries}] sleep {delay}s — {e}", file=sys.stderr)
                time.sleep(delay)
                delay *= 2
    print(f"[FAIL] {max_retries} retries 후 실패: {last_exc}", file=sys.stderr)
    return None


def install_tool_if_missing(tool: str, install_cmd: list[str]) -> bool:
    """도구 PATH에 없으면 자동 설치 후 재확인."""
    if shutil.which(tool):
        return True
    print(f"[INSTALL] {tool} 자동 설치: {' '.join(install_cmd)}", file=sys.stderr)
    try:
        subprocess.run(install_cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        print(f"[FAIL] {tool} 설치 실패: {e.stderr}", file=sys.stderr)
        return False
    return shutil.which(tool) is not None


def safe_write(path: Path | str, content: bytes | str, max_lock_wait: int = 60) -> bool:
    """파일 잠금 폴링 후 쓰기. 실패 = False."""
    p = Path(path)
    if p.exists() and not wait_unlock(p, max_sec=max_lock_wait):
        return False
    try:
        if isinstance(content, str):
            p.write_text(content, encoding="utf-8")
        else:
            p.write_bytes(content)
        return True
    except (PermissionError, OSError) as e:
        print(f"[FAIL] write {p}: {e}", file=sys.stderr)
        return False


if __name__ == "__main__":
    print(__doc__)
