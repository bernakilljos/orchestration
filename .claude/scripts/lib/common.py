#!/usr/bin/env python3
"""
Shared utility library for orchestration_v1 scripts.

Consolidates: log(), get_infra(), ensure_table(), scan(), render(), search()
Eliminates duplication across 42+ scripts.

Usage:
    from lib.common import log, get_infra, ensure_table, scan, render, search
    log('INFO', 'Operation started')
    infra = get_infra()
    conn = ensure_table(conn, 'tasks', TASKS_SCHEMA)
"""

import sys
import os
import json
import sqlite3
import logging
from pathlib import Path
from typing import Dict, List, Optional, Any
from datetime import datetime
import hashlib
import re
import subprocess

# Global logger
_logger = None

def _get_logger():
    """Lazy initialize logger."""
    global _logger
    if _logger is None:
        _logger = logging.getLogger(__name__)
        _logger.setLevel(logging.DEBUG)

        # Log directory
        log_dir = Path(__file__).resolve().parents[2] / "logs"  # .claude/logs (lib -> scripts -> .claude)
        log_dir.mkdir(parents=True, exist_ok=True)

        # Console handler
        ch = logging.StreamHandler(sys.stdout)
        ch.setLevel(logging.INFO)

        # File handler
        fh = logging.FileHandler(log_dir / "common.log", encoding='utf-8')
        fh.setLevel(logging.DEBUG)

        # Formatter
        fmt = logging.Formatter('[%(asctime)s] %(levelname)s: %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
        ch.setFormatter(fmt)
        fh.setFormatter(fmt)

        _logger.addHandler(ch)
        _logger.addHandler(fh)

    return _logger

def log(level: str, msg: str, **kwargs):
    """
    Unified logging: write to console + file.

    Args:
        level: 'DEBUG', 'INFO', 'WARN', 'ERROR', 'CRITICAL'
        msg: Message
        **kwargs: Extra fields (logged as JSON)
    """
    logger = _get_logger()
    level_name = level.upper()

    if kwargs:
        msg = f"{msg} | {json.dumps(kwargs)}"

    getattr(logger, level_name.lower())(msg)

def get_infra() -> Dict[str, Path]:
    """
    Get infrastructure paths (kit root, state, logs, tasks, etc.)

    Returns:
        dict with: root, state_dir, logs_dir, tasks_dir, done_dir, locks_dir, scripts_dir
        Raises if paths don't exist.
    """
    root = Path(__file__).parent.parent.parent.parent  # lib -> scripts -> .claude -> root

    infra = {
        'root': root,
        'state_dir': root / '.claude' / 'state',
        'logs_dir': root / '.claude' / 'logs',
        'tasks_dir': root / '.claude' / 'tasks',
        'done_dir': root / '.claude' / 'tasks' / 'done',
        'locks_dir': root / '.claude' / 'tasks' / 'locks',
        'scripts_dir': root / '.claude' / 'scripts',
        'lib_dir': root / '.claude' / 'scripts' / 'lib',
        'hooks_dir': root / '.claude' / 'hooks',
        'rules_dir': root / '.claude' / 'rules',
        'skills_dir': root / '.claude' / 'skills',
        'plugins_dir': root / 'plugins',
    }

    # Verify critical paths exist
    for key in ['root', 'state_dir', 'logs_dir', 'tasks_dir']:
        if not infra[key].exists():
            log('ERROR', f"Infrastructure path missing: {key} = {infra[key]}")
            raise FileNotFoundError(f"{key} not found at {infra[key]}")

    return infra

def ensure_table(conn: sqlite3.Connection, table_name: str, schema: Dict[str, str]) -> sqlite3.Connection:
    """
    Ensure table exists with given schema. Create if missing.

    Args:
        conn: SQLite connection
        table_name: Name of table
        schema: Dict mapping column_name -> type (e.g., {'id': 'INTEGER PRIMARY KEY', 'name': 'TEXT'})

    Returns:
        conn (unchanged)

    Raises:
        ValueError if schema is invalid
    """
    if not table_name or not schema:
        raise ValueError(f"Invalid table_name or schema: {table_name}, {schema}")

    cursor = conn.cursor()

    # Check if table exists
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,)
    )

    if cursor.fetchone():
        log('DEBUG', f"Table {table_name} already exists")
        return conn

    # Build CREATE TABLE
    cols = ', '.join([f"{k} {v}" for k, v in schema.items()])
    sql = f"CREATE TABLE {table_name} ({cols})"

    try:
        cursor.execute(sql)
        conn.commit()
        log('INFO', f"Created table {table_name}")
    except sqlite3.Error as e:
        log('ERROR', f"Failed to create table {table_name}: {e}")
        raise

    return conn

def scan(path: str, pattern: str, recursive: bool = True) -> List[Path]:
    """
    Scan filesystem for files matching pattern.

    Args:
        path: Directory to scan
        pattern: Glob pattern (e.g., '*.py', '**/*.md')
        recursive: If True, search recursively (prepend ** if needed)

    Returns:
        List of Path objects
    """
    root = Path(path)
    if not root.exists():
        log('WARN', f"Scan path does not exist: {path}")
        return []

    if recursive and not pattern.startswith('**'):
        pattern = f"**/{pattern}"

    try:
        results = list(root.glob(pattern))
        log('DEBUG', f"Scanned {path} with pattern {pattern}: {len(results)} results")
        return sorted(results)
    except Exception as e:
        log('ERROR', f"Scan failed: {path} / {pattern}: {e}")
        return []

def render(template: str, context: Dict[str, Any]) -> str:
    """
    Simple template rendering: replace {{key}} with context[key].

    Args:
        template: Template string with {{key}} placeholders
        context: Dict with values

    Returns:
        Rendered string
    """
    result = template
    for key, value in context.items():
        placeholder = f"{{{{{key}}}}}"
        result = result.replace(placeholder, str(value))
    return result

def search(query: str, files: List[Path], case_sensitive: bool = False) -> List[tuple]:
    """
    Search for query string in files.

    Args:
        query: Search string (supports regex if starts with '/')
        files: List of file paths to search
        case_sensitive: Case sensitivity

    Returns:
        List of (file, line_num, line_text) tuples
    """
    results = []

    is_regex = query.startswith('/')
    if is_regex:
        query = query[1:]  # Strip leading '/'

    flags = 0 if case_sensitive else re.IGNORECASE

    try:
        pattern = re.compile(query, flags) if is_regex else None
    except re.error as e:
        log('ERROR', f"Invalid regex pattern: {query}: {e}")
        return []

    for filepath in files:
        if not filepath.exists():
            continue

        try:
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                for line_num, line in enumerate(f, 1):
                    if pattern:
                        match = pattern.search(line)
                    else:
                        match = query.lower() in line.lower() if not case_sensitive else query in line

                    if match:
                        results.append((filepath, line_num, line.rstrip()))
        except Exception as e:
            log('WARN', f"Could not search {filepath}: {e}")

    log('DEBUG', f"Search for '{query}' in {len(files)} files: {len(results)} matches")
    return results

def silent_fail_audit() -> List[tuple]:
    r"""
    Audit codebase for silent fail patterns: except[^:]*:\s*pass

    Returns:
        List of (file, line_num, line_text) tuples
    """
    infra = get_infra()

    scripts = scan(str(infra['scripts_dir']), '*.py')
    scripts += scan(str(infra['plugins_dir']), '*.py', recursive=True)

    pattern = r'except[^:]*:\s*pass'
    results = search(f"/{pattern}", scripts)

    log('INFO', f"Silent fail audit: found {len(results)} instances")
    return results

def hash_content(content: str, length: int = 16) -> str:
    """
    SHA-256 hash of content, truncated.

    Args:
        content: String to hash
        length: Truncate to N chars

    Returns:
        Hex hash
    """
    return hashlib.sha256(content.encode('utf-8')).hexdigest()[:length]


_RX_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_date(s: str) -> bool:
    """66차: 형식뿐 아니라 실제 달력 날짜인지 (2026-02-30 = 거짓)."""
    if not _RX_DATE.match(s or ""):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False
_RX_SLUG = re.compile(r"^[A-Za-z0-9_-]+$")


def memory_validity(fm: Dict[str, Any], today: Optional[str] = None, lookup=None) -> Dict[str, Any]:
    """65차: 메모리 사실의 시간 유효성 판정 (Graphiti valid_to 원칙 · recall-memory·lookup-rule 공통 정본).

    valid_until = 그 사실이 더 이상 참이 아니게 된 날(그날 포함 무효). superseded_by = 대체한 메모리 이름(또는 외부 참조 문구).
    state: current(현재) · scheduled(대체 예정 — 아직 현재) · superseded(대체됨) · expired(만료 — 대체 없음)
    lookup(name) -> frontmatter dict | None: 대체 체인을 따라가 현재 사실까지 (순환·없는 대상 = problem 기록 · 최대 10단계).
    이름 형식([A-Za-z0-9_-])이 아닌 대체 대상은 외부 참조(예: 'CLAUDE.md §3.2')로 보고 존재 검사를 하지 않는다."""
    today = today or datetime.now().strftime("%Y-%m-%d")
    vu = str(fm.get("valid_until") or "").strip()
    sup = str(fm.get("superseded_by") or "").strip()
    out: Dict[str, Any] = {"state": "current", "label": "", "chain": [], "problem": None, "lower_rank": False}
    bad_date = bool(vu) and not _valid_date(vu)
    if bad_date:
        out["problem"] = "bad_date"
    due = (not vu) or bad_date or vu <= today       # 날짜 형식 오류 = 보수적으로 이미 지난 것으로 본다
    if sup and not due:
        out.update(state="scheduled", label="[대체 예정 %s → %s] " % (vu, sup))
        return out
    if sup:
        chain, seen, cur = [sup], set(), sup
        while lookup is not None and _RX_SLUG.match(cur):
            if len(chain) > 10:
                out["problem"] = "depth_exceeded"          # 66차: 10단계 초과를 문제 없음으로 끝내지 않음
                break
            if cur in seen:
                out["problem"] = "cycle"
                break
            seen.add(cur)
            nxt = lookup(cur)
            if nxt is None:
                out["problem"] = out["problem"] or "missing"
                break
            n_sup = str(nxt.get("superseded_by") or "").strip()
            n_vu = str(nxt.get("valid_until") or "").strip()
            if n_vu and not _valid_date(n_vu):
                out["problem"] = "target_bad_date"
                break
            if not n_sup:
                if n_vu and n_vu <= today:
                    out["problem"] = "target_expired"      # 66차: 대체 대상이 대체 없이 만료 — 현재 사실처럼 끝내지 않음
                break                                   # 대상이 현재 사실
            if n_vu and n_vu > today:
                break                                   # 대상이 아직 대체 예정 = 현재 사실
            if n_sup in chain:
                out["problem"] = "cycle"
                break
            chain.append(n_sup)
            cur = n_sup
        out["chain"] = chain
        note = {"missing": " (대체 대상 확인 불가)", "cycle": " (대체 순환)", "bad_date": " (날짜 형식 오류)",
                "target_expired": " (대체 대상도 만료)", "target_bad_date": " (대체 대상 날짜 오류)",
                "depth_exceeded": " (대체 체인 10단계 초과)"}.get(out["problem"], "")
        out.update(state="superseded", lower_rank=True,
                   label="[대체됨 %s → %s]%s " % (vu or "?", " → ".join(chain), note))
        return out
    if vu and (bad_date or vu <= today):
        out.update(state="expired", lower_rank=True,
                   label="[만료 %s]%s " % (vu, " (날짜 형식 오류)" if bad_date else ""))
    return out


if __name__ == '__main__':
    # Test
    log('INFO', 'common.py loaded')
    infra = get_infra()
    log('INFO', f"Infrastructure root: {infra['root']}")

    # Audit silent fails
    silent_fails = silent_fail_audit()
    if silent_fails:
        print(f"\n=== Silent Fail Audit ({len(silent_fails)} instances) ===")
        for filepath, line_num, line_text in silent_fails[:10]:
            print(f"{filepath}:{line_num}: {line_text.strip()}")
        if len(silent_fails) > 10:
            print(f"... and {len(silent_fails) - 10} more")
