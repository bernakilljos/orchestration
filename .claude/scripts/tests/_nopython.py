"""«python 없는 PC» 를 흉내 낼 때 쓰는 도구 폴더 (R375#4 Linux CI 35건).

Git for Windows 의 usr/bin 에는 python 이 없지만 Linux 의 /usr/bin 에는 cat·grep 과 python3 가 같이 있다.
그 폴더를 PATH 에 그대로 넣으면 «python 없음» 이 되지 않는다 → python 계열만 뺀 링크 폴더를 만들어 쓴다."""
import atexit
import os
import re
import shutil
import tempfile
from pathlib import Path

_PY_RX = re.compile(r"^(?:python|py)(?:[\d.]*)(?:\.exe)?$", re.I)
_CACHE: dict = {}


def tools_without_python(tools) -> Path:
    """tools 에 python 이 없으면 그대로, 있으면 python 만 뺀 링크 폴더 (한 프로세스에서 한 번만 만듦)."""
    tools = Path(tools)
    if not any(_PY_RX.match(n) for n in os.listdir(tools)):
        return tools
    key = str(tools)
    if key not in _CACHE:
        d = Path(tempfile.mkdtemp(prefix="nopy-tools-"))
        atexit.register(shutil.rmtree, d, ignore_errors=True)
        for n in os.listdir(tools):
            if _PY_RX.match(n) or (tools / n).is_dir():
                continue
            try:
                os.symlink(tools / n, d / n)
            except OSError:                      # 링크 권한 없는 Windows — 작은 폴더에서만 쓰인다
                shutil.copy2(tools / n, d / n)
        _CACHE[key] = d
    return _CACHE[key]
