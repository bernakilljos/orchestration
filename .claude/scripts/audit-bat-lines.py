"""
.bat 파일의 cmd parsing 깨짐 전수 조사 (강화판).

방식 1 (단독 라인): 각 echo/rem 라인을 별도 .bat 에서 실행
방식 2 (컨텍스트):  한 .bat 의 모든 echo/rem 라인을 한 .bat 에 모아 실행
                   -> install.bat 자체의 chcp 65001 + 누적 컨텍스트 재현

방식 1 만으로는 사용자가 본 install.bat:658 같은 누적 컨텍스트 깨짐을 못 잡음.
방식 2 추가로 진짜 전수 검증.
"""
import os
import subprocess
import re
import sys
import io
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# 대상·스탬프가 모두 상대경로라 저장소 루트로 옮긴다 — 다른 폴더에서 불리면 그 폴더에 .claude/state/ 가 생겼다(10-26 nextjs/.claude)
os.chdir(Path(__file__).resolve().parents[2])

TARGETS = [
    'install.bat',
    'install_codex.bat',
    'install_gemini.bat',
    'setup/setup.bat',
    'setup/install-from-git.bat',
] + sorted(str(p) for p in Path('setup/modules').glob('*.bat'))

# OS-agnostic 임시 디렉토리 (Windows TEMP / Unix /tmp 자동)
_TMP = Path(tempfile.gettempdir())
# 2026-11-18 (R288): 고정 이름(_audit_line.bat·_audit_ctx.bat) → 프로세스 고유 (세션 2~3개가 같은 Stop 에 겹쳐 서로 덮어쓰던 것)
TMP_LINE = _TMP / f'_audit_line_{os.getpid()}.bat'

# 2026-10-06 — Stop hook 으로 매 턴 254초(실측) 돌며 CPU 를 먹어 응답이 느려졌다.
#   대상 .bat 이 마지막 감사 이후 안 바뀌었으면 건너뛴다 (--force 로 강제).
_STAMP = Path('.claude/state/audit-bat-lines.stamp')
if '--force' not in sys.argv and _STAMP.exists():
    _last = _STAMP.stat().st_mtime
    if all(Path(t).stat().st_mtime <= _last for t in TARGETS if Path(t).exists()):
        sys.exit(0)
TMP_CTX = _TMP / f'_audit_ctx_{os.getpid()}.bat'

import atexit
atexit.register(lambda: [f.unlink(missing_ok=True) for f in (TMP_LINE, TMP_CTX)])   # 예외 종료에도 임시 파일 정리

errors = []


sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
from bat_echo_safe import echo_text_only  # noqa: E402  12-27 96차 #1: echo 줄을 리다이렉트·파이프째 실행하던 것 (audit-all 과 같은 결함)


def run_cmd(bat_path, timeout=10):
    return subprocess.run(
        ['cmd', '/c', str(bat_path)],
        capture_output=True, text=True, timeout=timeout,
        encoding='utf-8', errors='replace'
    )


def collect_errors(combined, target, line_no_or_ctx):
    out = []
    for m in re.finditer(r"'([^']+)'\s+is not recognized", combined):
        out.append((target, line_no_or_ctx, f"NOT_RECOGNIZED: '{m.group(1)}'"))
    if 'unexpected at this time' in combined:
        out.append((target, line_no_or_ctx, "UNEXPECTED_AT_THIS_TIME"))
    return out


for target in TARGETS:
    if not Path(target).exists():
        continue
    content = Path(target).read_text(encoding='utf-8', errors='replace')
    lines = content.splitlines()

    # ---- 방식 1: 단독 라인 ----
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not (stripped.startswith('echo ') or stripped.startswith('echo.') or
                stripped.startswith('rem ') or stripped == 'echo.'):
            continue
        if not re.search(r'[가-힯]', stripped):
            continue
        TMP_LINE.write_text(f"@echo off\r\nchcp 65001 >nul\r\n{echo_text_only(stripped)}\r\n", encoding='utf-8')
        try:
            r = run_cmd(TMP_LINE, timeout=5)
            errors.extend(collect_errors((r.stdout or '') + (r.stderr or ''), target, str(i)))
        except Exception as e:
            errors.append((target, str(i), f'EXEC_ERR: {e}'))

    # ---- 방식 2: 컨텍스트 (모든 echo/rem 한 .bat) ----
    bat_lines = ['@echo off', 'chcp 65001 >nul', 'setlocal enabledelayedexpansion']
    has_korean = False
    for line in lines:
        stripped = line.strip()
        if not (stripped.startswith('echo ') or stripped.startswith('echo.') or
                stripped.startswith('rem ') or stripped == 'echo.'):
            continue
        if re.search(r'[가-힯]', stripped):
            has_korean = True
        bat_lines.append(echo_text_only(stripped))
    bat_lines.append('exit /b 0')

    if has_korean:
        TMP_CTX.write_text('\r\n'.join(bat_lines) + '\r\n', encoding='utf-8')
        try:
            r = run_cmd(TMP_CTX, timeout=15)
            errors.extend(collect_errors((r.stdout or '') + (r.stderr or ''),
                                          target, 'CONTEXT'))
        except Exception as e:
            errors.append((target, 'CONTEXT', f'EXEC_ERR: {e}'))


TMP_LINE.unlink(missing_ok=True)
TMP_CTX.unlink(missing_ok=True)

_STAMP.parent.mkdir(parents=True, exist_ok=True)
_STAMP.touch()
if errors:
    print(f"=== {len(errors)} broken pattern(s) ===")
    for t, loc, s in errors:
        print(f"  {t}@{loc}: {s}")
    sys.exit(1)
else:
    print("=== ALL OK — 단독 + 컨텍스트 전수 검사 통과 ===")
    sys.exit(0)
