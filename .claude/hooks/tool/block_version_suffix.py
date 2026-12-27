"""block-version-suffix.sh 이식 — 산출물 파일명 -v2/_v2 접미사 차단 (exit 2 · 메시지는 stdout)."""
from __future__ import annotations

import os
import re

from _common import Result, bash_basename, bash_cat, sed_json_value

MSG = """
[X] [BLOCK] 산출물 버전 접미사 감지!

  규칙: 빌드 결과물 (.docx/.pptx/.pdf 등) 에 -v2, -v3, _v2 자동 추가 금지

  금지:   report-v2.docx, slides_v3.pptx
  허용:   report.docx (원본 덮어쓰기), report.docx.bak (백업)

  방법:
  1. 파일 잠겨있으면 -> 사용자에게 알림 ("원본 닫아주세요")
  2. 파일 접근 가능하면 -> .bak 백업 후 원본 자리에 덮어쓰기
  3. 버전은 사용자 명시 요청 시만

  상세: .claude/rules/teaching-doc.md § 산출물 명명
         feedback_no_version_suffix.md

"""

_VER = re.compile(r"-v[0-9]|_v[0-9]", re.I)
_EXT = re.compile(r"\.(docx|pptx|pdf|xlsx|doc|ppt|md|txt|html|rst|adoc|ipynb)$", re.I)


def _paths():
    """정본 경로 모듈 lib/paths (protect_critical_files 와 같은 방식 · 못 읽으면 None)."""
    import sys
    lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "lib")
    try:
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import paths  # noqa: PLC0415
        return paths
    except Exception:  # noqa: BLE001
        return None


def _in_temp(fp: str) -> bool:
    """시스템 임시 폴더 안의 일회성 파일인가 (12-27 결함 점검 영역2: scratchpad 의 커밋 메시지 txt 를 산출물로 보고 막던 오탐).
    산출물은 저장소·문서 폴더에 남는 것 — 임시 폴더 안은 대상이 아니다. 모르면 False (검사 계속 = 보수).
    143차 설계 검증 보완 (셸 판 block-version-suffix.sh 와 같은 조건):
      임시 폴더 = 환경 변수 TEMP → TMP 만 (없으면 면제 없음) · «..» 가 든 경로 X
      임시 폴더가 드라이브·파일 시스템 루트처럼 얕으면(2단 미만) X
      임시 폴더 아래라도 .git 이 있는 폴더(게이트 격리 작업 트리 등 저장소 사본) 안이면 X
      포함 판정 = 정본 paths.is_under (링크를 풀어 밖으로 나가면 X · 셸 판은 링크를 못 풀어 문자열 접두만)."""
    td = os.environ.get("TEMP") or os.environ.get("TMP") or ""
    fp = fp.replace("\\\\", "\\")
    if not td or ".." in fp:
        return False
    pm = _paths()
    if pm is None:
        return False
    try:
        if len([x for x in pm.canon(td).replace("\\", "/").split("/") if x and not x.endswith(":")]) < 2:
            return False
        if not pm.is_under(fp, td) or pm.same(fp, td):
            return False
        d = os.path.dirname(fp)
        while d and not pm.same(d, td) and pm.is_under(d, td):
            if os.path.exists(os.path.join(d, ".git")):
                return False
            nd = os.path.dirname(d)
            if nd == d:
                break
            d = nd
    except (OSError, ValueError):
        return False
    return True


def run(ctx):
    inp = bash_cat(ctx.raw)
    fp = sed_json_value(inp, "file_path")
    if not fp:
        return None
    base = bash_basename(fp)
    if not base:
        return None
    if _VER.search(base) and _EXT.search(base) and not _in_temp(fp):   # 143차 5: 접미사 파일만 경로 판정
        return Result(2, MSG, "")
    return None
