"""CI 추적 시험 결과 — pytest junitxml 에서 지정한 시험(nodeid)의 실제 결과를 구조화해 한 줄씩 출력 (dc884016 · R371 C3).

특정 줄이 SKIPPED 목록에 «없다» 는 것만으로 실행 PASS 를 판정하지 않기 위해, 대상 시험이 수집·실행됐는지와 결과
(passed · failed · error · skipped(사유) · 미수집)를 junit 결과에서 직접 읽는다.

usage: python ci_tracked_tests.py <junit.xml> <추적 목록 파일>
  추적 목록: 줄마다 `<파일명>::<시험 이름>` (# 주석·빈 줄 무시) · 매개변수 시험은 이름 접두로 모두 대응
출력: 첫 줄 요약 + 대상별 1줄 · 종료 코드 0 (판정은 출력으로만 · CI 실패 여부는 pytest 종료 코드가 결정)
"""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

_HOME = re.compile(r"([A-Za-z]:[\\/]+Users[\\/]+|/home/|/Users/)[^\\/\s]+")


def _clean(s: str) -> str:
    """공개 주석용 — 사용자 홈 경로의 사용자명 가림 · 줄바꿈 제거 · 160자."""
    t = _HOME.sub(r"\1<user>", " ".join((s or "").split()))
    return re.sub(r"pytest-of-[^\\/\s]+", "pytest-of-<user>", t)[:160]    # pytest 임시 폴더 이름의 사용자명도 가림


def tracked(path: Path) -> list:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def summary(junit: str, rc: str) -> str:
    """e9b5a5b8 P0: 단계 결과 집계 한 줄 — pytest 종료 코드 + junit 수집·통과·실패·오류·건너뜀 (작업 success 와 구분 · 결과 없음 = 판정 불가)."""
    try:
        root = ET.parse(junit).getroot()
    except (OSError, ET.ParseError) as e:
        return f"rc={rc} · junit 없음·파싱 실패({type(e).__name__}) — 수집·실행 수 판정 불가"
    n = f = e = s = 0
    for tc in root.iter("testcase"):
        n += 1
        if tc.find("failure") is not None:
            f += 1
        elif tc.find("error") is not None:
            e += 1
        elif tc.find("skipped") is not None:
            s += 1
    verdict = "통과" if rc == "0" and f == 0 and e == 0 and n > 0 else "실패·미완(PASS 로 세지 않음)"
    return f"rc={rc} · 수집 {n} · 통과 {n - f - e - s} · 실패 {f} · 오류 {e} · 건너뜀 {s} · {verdict}"


def main(argv) -> int:
    if len(argv) >= 4 and argv[1] == "--summary":
        print(summary(argv[2], argv[3]))
        return 0
    if len(argv) < 3:
        print("[추적] 사용법 오류 — junit 경로·목록 파일 필요")
        return 0
    want = tracked(Path(argv[2]))
    if not want:
        print("[추적] 대상 없음 (목록 파일 없음·비어 있음)")
        return 0
    try:
        root = ET.parse(argv[1]).getroot()
    except (OSError, ET.ParseError) as e:
        print(f"[추적] 결과 파일 없음·파싱 실패 — 판정 불가 ({type(e).__name__}) · 대상 {len(want)}건 미확인")
        return 0
    cases = []
    for tc in root.iter("testcase"):
        cls = (tc.get("classname") or "").replace("\\", "/")
        f = cls.split(".")[-1] if "." in cls else cls          # pytest classname = 경로를 점으로 이은 모듈명
        cases.append((f, tc.get("name") or "", tc))
    out = []
    for w in want:
        fname, _, tname = w.partition("::")
        mod = Path(fname).stem
        hits = [tc for f, n, tc in cases if f == mod and (n == tname or n.startswith(tname + "["))]
        if not hits:
            out.append(f"{w} = 미수집 (선택 제외·수집 실패·이름 변경 — 실행 안 됨)")
            continue
        for tc in hits:
            sk, fa, er = tc.find("skipped"), tc.find("failure"), tc.find("error")
            if fa is not None:
                res = "failed"
            elif er is not None:
                res = "error"
            elif sk is not None:
                res = "skipped · " + _clean(sk.get("message") or sk.text or "")
            else:
                res = "passed"
            out.append(f"{w}{tc.get('name')[len(tname):] if tc.get('name') != tname else ''} = {res} ({tc.get('time') or '?'}s)")
    print(f"[추적] 대상 {len(want)}건 · 결과 {len(out)}줄 (junit 직접 판정)")
    for ln in out:
        print(ln)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
