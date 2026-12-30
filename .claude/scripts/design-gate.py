#!/usr/bin/env python
"""design-gate.py — 디자인 검증 정본 (R275 · 2026-11-16 사용자 지시 "Design Ownership Lock · Golden Baseline ·
Visual Quality Gate · Anti-Ping-Pong 연결 · 서비스 UI 와 상태줄은 다른 검증 대상").

대상 두 종류 (섞지 않는다):
  statusline  — 상태줄의 «구조» (기준선 줄 수 · 2026-11-16 기준선 10줄 — 이 검사는 빈 입력 {} 으로 렌더해 세션 기록이 필요한 «비용» 줄이 빠진다 · 실제 VS Code 화면은 비용 포함 11줄 (R341 실측 · R336 의 «비용 줄 없음» 기록은 잘못된 경로 입력으로 생긴 오판이라 정정)) (줄 수 · 줄별 라벨 · 왼쪽/오른쪽 │ 칸 위치). 값은 비교하지 않는다.
  image:<이름> — 서비스 UI 화면 캡처 PNG. 승인된 기준 PNG 와 픽셀 차이 비율을 비교한다.

  Golden Baseline       baseline statusline | image-baseline <이름> <png>  → .claude/design-baseline/ (git 추적 · 승인 기준)
  Visual Quality Gate   check statusline     | image <이름> <현재 png> [--threshold 0.02]
  Design Ownership Lock 기준과 다르면 FAIL · 해제(unlock <대상> <사유>, 1시간) 없이 바뀐 것은 UNAUTHORIZED = «임의변경»
  Anti-Ping-Pong        check statusline 이 anti-ping-pong 의 statusline_context.py 반복 수정(5회+ block)도 함께 본다

기록: .claude/logs/design-gate.log (append · 시각 · 대상 · 판정) — 상태줄 통제 줄 «임의변경» 의 원천 (계측 시작 전 = 미측정).
종료 코드: 0 PASS · 1 FAIL(해제 상태의 변경 포함) · 2 UNAUTHORIZED · 3 기준 없음/실행 불가(미측정).

디자인 검증 절차 (Q03 W6 · 2026-12-23 · 설계서 Q03_specialist_agents_design_20261223.md § 4.3) — 제품 이름·포트를 모르는 채 인자로만 받는다:
  trigger <제품> [--done N --total M] [--runnable]   시작 판정 (출력만 · 개발을 멈추지 않음): REVIEW_DUE · EARLY_OK · NOT_YET · UNKNOWN(분모 없음)
  discover <폴더>                      화면 종류 판별 (R800 · 읽기만): FOUND(웹·모바일·PC·문서와 근거·실행 방법·주소) · SKIP(화면 없음) · UNKNOWN(판별 불가 = 3)
  screens-add <제품> --kind <종류> --path <경로> [--url U | --file F]   화면 목록 (ID = <제품>:<종류>:<경로 슬러그>)
  capture-record <제품> <화면ID> <png> --sha <커밋> [--viewport 1440x900] [--state default] [--masked]   캡처 기록 (같은 지문 = 생략)
  review-pack <제품> --sha <커밋>       검토 묶음 (누락 화면 missing · 마스킹 안 된 캡처는 외부 전달 목록에서 제외)
  review-record <제품> <화면ID> --sha <커밋> --by <평가자> --scores <json> [--notes …] [--asset-kind …]   평가 (평가자별 회차 추가 · 덮지 않음)
  score <제품> --sha <커밋>             점수 — 범위 100% + 평가자 수 충족 + 캡처 지문 일치일 때만 점수·PASS/FAIL · 그 전 PARTIAL · 캡처 0 = UNMEASURED(3)
  기록: <DESIGN_REVIEW_ROOT 또는 .ai-collab/evidence/design>/<제품>/screens.json·captures.jsonl·reviews.jsonl (추가만 · PNG 없음)
  PNG: <DESIGN_REVIEW_PNG_ROOT 또는 .claude/state/design-review>/<제품>/<커밋>/ (git 미추적)
  평가 기준: 선언 파일 design_review (rubric·min_reviewers·pass_score·trigger_pct) — 없으면 종료 코드 3 (미측정)
  실제 캡처·외부 게시는 하지 않는다 (사용자 승인 뒤 · 설계서 § 8 1~3 «승인 대기»).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parent.parent.parent)
BASE = ROOT / ".claude" / "design-baseline"
LOG = ROOT / ".claude" / "logs" / "design-gate.log"
UNLOCK = ROOT / ".claude" / "state" / "design-unlock.json"
SL = ROOT / ".claude" / "scripts" / "statusline_context.py"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
UNLOCK_SEC = 3600

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _cells(s: str) -> int:
    """화면 칸 수 — R375 73차 P1: 상태줄과 같은 정본(statusline_context.cell_width) 재사용.
    종전 글자별 합은 ZWJ 가족 이모지 11칸(정본 7)·폭 1 글자 뒤 VS16(⚠️) 1칸(정본 2)·키캡 1칸(정본 2) 으로 상태줄 계산과 달랐다."""
    import sys as _sys
    from pathlib import Path as _P
    _d = str(_P(__file__).resolve().parent)
    if _d not in _sys.path:
        _sys.path.insert(0, _d)
    from statusline_context import cell_width
    return cell_width(s)


def signature(text: str) -> dict:
    """상태줄 출력 → 구조 서명 (값 제외). 줄마다 왼쪽 라벨·│ 위치, 오른쪽 쌍(▶ 뒤) 라벨·│ 위치."""
    rows = []
    for raw in [r for r in text.splitlines() if r.strip()]:
        cha = re.search(r"\x1b\[(\d+)G\s*│", raw)   # 동결 전제: 왼쪽 │ 는 CHA 로 칸 고정 (operational-freeze)
        ln = ANSI.sub("", raw)
        if "│" not in ln:
            rows.append({"label": ln.strip()[:12], "bar": None, "right": None, "rbar": None})
            continue
        left, rest = ln.split("│", 1)
        row = {"label": re.sub(r"\s+", "", left), "bar": _cells(left), "cha": int(cha.group(1)) if cha else None,
               "right": None, "rbar": None}
        if "▶" in rest and "│" in rest.split("▶", 1)[1]:
            pre, post = rest.split("▶", 1)
            rlab, _ = post.split("│", 1)
            row["right"] = re.sub(r"\s+", "", rlab)
            row["rbar"] = _cells(rlab)
        rows.append(row)
    return {"rows": len(rows), "items": rows}


def render_statusline(columns: int = 250) -> str:
    env = dict(os.environ, COLUMNS=str(columns), CLAUDE_PROJECT_DIR=str(ROOT), PYTHONIOENCODING="utf-8")
    env.pop("STATUSLINE_MAX_COLS", None)
    env["STATUSLINE_NO_BAND"] = "1"   # R421: 동결 기준 = 띠(mod token-band) 없는 11줄 배치 · 띠는 동결 배치 위의 덧씌움이라 검사에서 뺀다 (mod 는 저장소 포함 · R430 동적)
    env["STATUSLINE_HEAVY_TTL"] = "0"  # R425: 검사는 캐시 없이 지금 값으로
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(SL)], input=b"{}", capture_output=True, env=env, timeout=60,
                           cwd=str(ROOT))
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def compare(base: dict, cur: dict) -> list:
    diffs = []
    if base.get("rows") != cur.get("rows"):
        diffs.append(f"줄 수 {base.get('rows')} → {cur.get('rows')}")
    # R375 50차: zip 은 짧은 쪽에서 멈춰 항목 수가 다르면(줄 수 같아도) 남는 항목을 비교하지 않았다
    if len(base.get("items", [])) != len(cur.get("items", [])):
        diffs.append(f"항목 수 {len(base.get('items', []))} → {len(cur.get('items', []))}")
    for i, (b, c) in enumerate(zip(base.get("items", []), cur.get("items", [])), 1):
        for k, name in (("label", "왼쪽 라벨"), ("bar", "왼쪽 │ 칸"), ("cha", "왼쪽 │ CHA 칸"), ("right", "오른쪽 라벨"),
                        ("rbar", "오른쪽 │ 폭")):
            if b.get(k) != c.get(k):
                diffs.append(f"{i}줄 {name} {b.get(k)!r} → {c.get(k)!r}")
    return diffs


def _unlocked(target: str) -> dict | None:
    try:
        u = json.loads(UNLOCK.read_text(encoding="utf-8")).get(target)
        if u and time.time() - float(u.get("ts", 0)) < UNLOCK_SEC:
            return u
    except (OSError, ValueError, TypeError):
        pass
    return None


def _dkey(diffs: list) -> str:
    """같은 위반(차이 내용이 같음)을 한 건으로 세기 위한 표지."""
    import hashlib
    return "#" + hashlib.sha1("|".join(sorted(diffs)).encode("utf-8")).hexdigest()[:10]


def _log(target: str, verdict: str, detail: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {verdict} {target} · {detail[:300]}\n")


def _ping_pong() -> str:
    """anti-ping-pong 연결 — statusline_context.py 반복 수정 상태 (block/warn/ok · 실패 = unknown)."""
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude" / "scripts" / "anti-ping-pong.py"), "check",
                            "--file", str(SL)], capture_output=True, timeout=20, cwd=str(ROOT))
        return json.loads(r.stdout.decode("utf-8", "replace") or "{}").get("status", "unknown")
    except Exception:
        return "unknown"


def cmd_baseline_statusline(columns: int = 250) -> int:
    if (BASE / "statusline.json").exists() and not _unlocked("statusline"):
        _log("statusline", "BASELINE-REFUSED", "해제 없이 승인 기준 덮어쓰기 시도")
        print("거부: 승인 기준이 이미 있음 — unlock statusline <사유> 후에만 다시 기준 저장 (Design Ownership Lock)")
        return 2
    sig = signature(render_statusline(columns))
    if sig["rows"] < 5:
        print(f"상태줄 출력이 {sig['rows']}줄 — 기준으로 저장하지 않음 (미측정)")
        return 3
    BASE.mkdir(parents=True, exist_ok=True)
    (BASE / "statusline.json").write_text(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "columns": columns, **sig},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    _log("statusline", "BASELINE", f"{sig['rows']}줄 기준 저장")
    print(f"상태줄 기준 저장: {sig['rows']}줄 → {BASE / 'statusline.json'}")
    return 0


def cmd_check_statusline(text: str | None = None, record: bool = True) -> int:
    bp = BASE / "statusline.json"
    if not bp.exists():
        print("상태줄 기준 없음 — 미측정 (baseline statusline 먼저)")
        return 3
    base = json.loads(bp.read_text(encoding="utf-8"))
    cur = signature(text if text is not None else render_statusline(int(base.get("columns") or 250)))
    if cur["rows"] < 5:
        if record:
            _log("statusline", "UNMEASURED", f"상태줄 출력 {cur['rows']}줄 (렌더 실패·빈 출력)")
        print(f"미측정: 상태줄 출력 {cur['rows']}줄 — 렌더 실패는 위반으로 기록하지 않음")
        return 3
    diffs = compare(base, cur)
    pp = _ping_pong() if text is None else "skip"
    if pp == "block" and not diffs:
        if record:
            _log("statusline", "PINGPONG", "statusline_context.py 같은 수정 5회+ 반복 (DESIGN_CONFLICT · 임의변경과 별개)")
        print("FAIL anti-ping-pong: 같은 수정 5회+ 반복 — 구조는 일치하나 자동 수정 중단 (DESIGN_CONFLICT)")
        return 1
    if not diffs:
        if record:
            _log("statusline", "PASS", f"{cur['rows']}줄 구조 일치 · ping-pong {pp}")
        print(f"PASS 상태줄 구조 일치 ({cur['rows']}줄) · anti-ping-pong {pp if pp != 'unknown' else '미측정'}")
        return 0
    verdict, rc = ("FAIL", 1) if _unlocked("statusline") else ("UNAUTHORIZED", 2)
    if record:
        _log("statusline", verdict, _dkey(diffs) + " " + "; ".join(diffs))
    print(f"{verdict} 상태줄 승인 구조와 다름 ({len(diffs)}건)" + ("" if rc == 1 else " — 해제 없이 바뀜 = 임의변경"))
    for d in diffs[:20]:
        print("  - " + d)
    return rc


def cmd_image_baseline(name: str, png: str) -> int:
    from PIL import Image
    if (BASE / f"image-{name}.png").exists() and not _unlocked(f"image:{name}"):
        _log(f"image:{name}", "BASELINE-REFUSED", "해제 없이 승인 기준 덮어쓰기 시도")
        print(f"거부: image-{name} 승인 기준이 이미 있음 — unlock image:{name} <사유> 후에만")
        return 2
    with Image.open(png) as im:
        im.load()
        BASE.mkdir(parents=True, exist_ok=True)
        im.convert("RGB").save(BASE / f"image-{name}.png")
    _log(f"image:{name}", "BASELINE", png)
    print(f"서비스 UI 기준 저장: image-{name}.png")
    return 0


def image_diff_ratio(a: str, b: str) -> float:
    from PIL import Image, ImageChops
    with Image.open(a) as ia, Image.open(b) as ib:
        x, y = ia.convert("RGB"), ib.convert("RGB")
        if x.size != y.size:
            return 1.0
        d = ImageChops.difference(x, y).convert("L").point(lambda v: 255 if v > 24 else 0)
        hist = d.histogram()
        return hist[255] / float(x.size[0] * x.size[1])


def cmd_image(name: str, png: str, threshold: float = 0.02) -> int:
    bp = BASE / f"image-{name}.png"
    if not bp.exists():
        print(f"서비스 UI 기준 없음 (image-{name}) — 미측정")
        return 3
    ratio = image_diff_ratio(str(bp), png)
    if ratio <= threshold:
        _log(f"image:{name}", "PASS", f"차이 {ratio:.4f} ≤ {threshold}")
        print(f"PASS 화면 차이 {ratio:.2%} (기준 {threshold:.0%} 이하)")
        return 0
    verdict, rc = ("FAIL", 1) if _unlocked(f"image:{name}") else ("UNAUTHORIZED", 2)
    _log(f"image:{name}", verdict, f"차이 {ratio:.4f} > {threshold}")
    print(f"{verdict} 화면 차이 {ratio:.2%} (기준 {threshold:.0%} 초과)")
    return rc


def cmd_unlock(target: str, reason: str) -> int:
    UNLOCK.parent.mkdir(parents=True, exist_ok=True)
    try:
        cur = json.loads(UNLOCK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    cur[target] = {"ts": time.time(), "reason": reason}
    UNLOCK.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    _log(target, "UNLOCK", reason)
    print(f"{target} 디자인 변경 허용 1시간 · 사유: {reason}")
    return 0


def violations(hours: float = 24) -> int | None:
    """최근 N시간 UNAUTHORIZED(임의변경) 수 · 기록 파일 없음 = None (미측정)."""
    if not LOG.exists():
        return None
    cut = time.time() - hours * 3600
    seen = set()
    for ln in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] UNAUTHORIZED (\S+) · (#\w+|\S+)", ln)
        if m and time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) >= cut:
            seen.add((m.group(2), m.group(3)))   # 같은 대상·같은 차이 = 1건 (검사를 여러 번 돌려도 부풀지 않음)
    return len(seen)


# ---- Q03 W6 디자인 검증 절차 ----
SCREEN_KINDS = ("menu", "route", "tab", "popup", "modal", "detail", "error", "empty")   # 화면 종류 스키마 식별자 (설계서 § 4.3)


def _review_root() -> Path:
    return Path(os.environ.get("DESIGN_REVIEW_ROOT") or ROOT / ".ai-collab" / "evidence" / "design")


def _png_root() -> Path:
    return Path(os.environ.get("DESIGN_REVIEW_PNG_ROOT") or ROOT / ".claude" / "state" / "design-review")


def _safe(name: str) -> str:
    s = re.sub(r"[^0-9A-Za-z가-힣._-]+", "-", str(name)).strip("-.")
    if not s:
        raise ValueError(f"이름이 비었거나 쓸 수 없는 글자뿐: {name!r}")
    return s


def design_review_policy() -> dict | None:
    """선언 파일 design_review 절 (DESIGN_REVIEW_MANIFEST 또는 .claude/config/agent-manifest.yaml|json) · 없음 = None."""
    cands = [Path(os.environ["DESIGN_REVIEW_MANIFEST"])] if os.environ.get("DESIGN_REVIEW_MANIFEST") else \
        [ROOT / ".claude" / "config" / "agent-manifest.yaml", ROOT / ".claude" / "config" / "agent-manifest.json"]
    for p in cands:
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
            if p.suffix in (".yaml", ".yml"):
                import yaml
                doc = yaml.safe_load(text) or {}
            else:
                doc = json.loads(text)
        except Exception:  # noqa: BLE001 — 읽지 못하면 미측정
            return None
        dr = doc.get("design_review") if isinstance(doc, dict) else None
        return dr if isinstance(dr, dict) else None
    return None


def rubric_errors(rubric) -> list:
    if not isinstance(rubric, dict) or not rubric:
        return ["design_review.rubric 없음"]
    bad = [k for k, v in rubric.items() if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0]
    if bad:
        return [f"rubric 가중치가 양수가 아님 {bad}"]
    total = sum(rubric.values())
    return [] if total == 100 else [f"rubric 가중치 합 {total} ≠ 100"]


def screen_id(product: str, kind: str, path: str) -> str:
    """화면 ID = <제품>:<종류>:<경로 슬러그> — 같은 입력 = 같은 ID (대소문자·구분자 차이 흡수)."""
    if kind not in SCREEN_KINDS:
        raise ValueError(f"알 수 없는 화면 종류 {kind!r} (허용 {list(SCREEN_KINDS)})")
    slug = re.sub(r"[^0-9a-z가-힣]+", "-", str(path).strip().lower()).strip("-") or "root"
    return f"{_safe(product)}:{kind}:{slug}"


def _pdir(product: str) -> Path:
    return _review_root() / _safe(product)


def _jsonl(p: Path) -> list:
    if not p.is_file():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _append(p: Path, rec: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_screens(product: str) -> dict:
    p = _pdir(product) / "screens.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def add_screen(product: str, kind: str, path: str, url: str | None = None, file: str | None = None) -> dict:
    sid = screen_id(product, kind, path)
    screens = load_screens(product)
    screens[sid] = {"id": sid, "kind": kind, "path": path, "url": url, "file": file,
                    "added_at": screens.get(sid, {}).get("added_at") or time.strftime("%Y-%m-%d %H:%M:%S")}
    d = _pdir(product)
    d.mkdir(parents=True, exist_ok=True)
    (d / "screens.json").write_text(json.dumps(screens, ensure_ascii=False, indent=1), encoding="utf-8")
    return screens[sid]


def _sha256_file(p: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def record_capture(product: str, sid: str, png: str, sha: str, viewport: str = "1440x900", state: str = "default",
                   masked: bool = False) -> dict:
    """캡처 1건 기록 → {"recorded": bool, "record": …} · 같은 화면·viewport·state·커밋에 같은 지문이면 재기록 생략 (비용 제어)."""
    if sid not in load_screens(product):
        raise ValueError(f"화면 목록에 없는 ID {sid!r} — screens-add 먼저")
    if not re.fullmatch(r"\d{2,5}x\d{2,5}", viewport or ""):
        raise ValueError(f"viewport 는 <폭>x<높이> (got {viewport!r})")
    digest = _sha256_file(png)
    cap = _pdir(product) / "captures.jsonl"
    for r in _jsonl(cap):
        if (r.get("screen_id"), r.get("viewport"), r.get("state"), r.get("commit_sha"), r.get("png_sha256")) == \
                (sid, viewport, state, sha, digest):
            return {"recorded": False, "record": r, "reason": "같은 지문 — 재기록 생략"}
    dst_dir = _png_root() / _safe(product) / _safe(sha)
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{_safe(sid.replace(':', '_'))}__{_safe(viewport)}__{_safe(state)}.png"
    import shutil
    shutil.copyfile(png, dst)
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "screen_id": sid, "png_sha256": digest, "viewport": viewport,
           "state": state, "commit_sha": sha, "masked": bool(masked), "png": str(dst)}
    _append(cap, rec)
    return {"recorded": True, "record": rec}


def _captures_for(product: str, sha: str) -> dict:
    """커밋 sha 의 화면별 최신 캡처 {screen_id: record}."""
    out: dict = {}
    for r in _jsonl(_pdir(product) / "captures.jsonl"):
        if r.get("commit_sha") == sha and r.get("screen_id"):
            out[r["screen_id"]] = r
    return out


def build_pack(product: str, sha: str) -> dict:
    """검토 묶음 — 목록 대비 캡처 누락(missing) · 외부 전달 후보는 masked=True 캡처만 (masked=False 제외 목록 따로)."""
    screens = load_screens(product)
    caps = _captures_for(product, sha)
    pol = design_review_policy() or {}
    return {"product": product, "commit_sha": sha, "screens": sorted(screens),
            "captured": sorted(caps), "missing": sorted(s for s in screens if s not in caps),
            "external": [{"screen_id": k, "png_sha256": v["png_sha256"], "viewport": v["viewport"], "state": v["state"]}
                         for k, v in sorted(caps.items()) if v.get("masked")],
            "excluded_unmasked": sorted(k for k, v in caps.items() if not v.get("masked")),
            "reference": pol.get("reference", "UNKNOWN"), "rubric": pol.get("rubric"),
            "external_publish": "승인 대기 — 원격 게시·ChatGPT 전달은 사용자 승인 뒤 (설계서 § 8-2)"}


def record_review(product: str, sid: str, sha: str, by: str, scores: dict, rubric: dict, notes: str = "",
                  asset_kind: str | None = None) -> dict:
    """평가 1건 — 평가자별 회차 추가 (덮지 않음) · 점수 키는 rubric 항목 · 0~가중치 · 그 커밋 캡처 지문에 묶음."""
    errs = rubric_errors(rubric)
    if errs:
        raise ValueError("; ".join(errs))
    if not by or not str(by).strip():
        raise ValueError("--by 평가자 필요")
    bad = sorted(set(scores) - set(rubric))
    if bad:
        raise ValueError(f"rubric 에 없는 항목 {bad}")
    # 12-24 검토 A 8: 빠진 항목을 받아 두면 점수 합에서 0점처럼 더해져 미측정이 FAIL 로 보였다 → 항목 전부 필요
    missing = sorted(set(rubric) - set(scores))
    if missing:
        raise ValueError(f"rubric 항목 누락 {missing} — 모든 항목 점수 필요 (빠진 항목을 0점으로 세지 않음)")
    over = sorted(k for k, v in scores.items() if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > rubric[k])
    if over:
        raise ValueError(f"점수 범위(0~가중치) 밖 {over}")
    cap = _captures_for(product, sha).get(sid)
    if cap is None:
        raise ValueError(f"커밋 {sha} 에 {sid} 캡처 기록 없음 — capture-record 먼저")
    p = _pdir(product) / "reviews.jsonl"
    rnd = 1 + sum(1 for r in _jsonl(p) if r.get("screen_id") == sid and r.get("by") == by and r.get("commit_sha") == sha)
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "screen_id": sid, "commit_sha": sha, "by": str(by).strip(),
           "round": rnd, "scores": scores, "png_sha256": cap["png_sha256"], "notes": notes[:2000], "asset_kind": asset_kind}
    _append(p, rec)
    return rec


def score_product(product: str, sha: str, rubric: dict, min_reviewers: int) -> dict:
    """화면별·제품별 점수 + 검증 범위. 캡처 0 = UNMEASURED · 평가자 수 미달·범위 100% 미만·지문 불일치 = PARTIAL(점수 판정 없음) ·
    전부 충족일 때만 score·verdict(PASS/FAIL · pass_score 는 선언 파일)."""
    errs = rubric_errors(rubric)
    if errs:
        return {"status": "ERROR", "errors": errs}
    screens = load_screens(product)
    caps = _captures_for(product, sha)
    if not caps:
        return {"status": "UNMEASURED", "reason": f"커밋 {sha} 캡처 0건", "discovered": len(screens)}
    latest: dict = {}
    for r in _jsonl(_pdir(product) / "reviews.jsonl"):
        if r.get("commit_sha") == sha and r.get("screen_id") in screens:
            latest.setdefault(r["screen_id"], {})[r.get("by")] = r     # 평가자별 마지막 회차
    per, unverified, mismatch = {}, [], []
    for sid in sorted(screens):
        revs = latest.get(sid, {})
        cap = caps.get(sid)
        ok_revs = {b: r for b, r in revs.items() if cap and r.get("png_sha256") == cap.get("png_sha256")}
        # 12-24 검토 A 8: 항목이 빠진 옛 기록은 평가로 세지 않는다 (빠진 항목 = 미측정 · 0점 아님)
        ok_revs = {b: r for b, r in ok_revs.items() if set(rubric) <= set((r.get("scores") or {}))}
        if cap and len(ok_revs) < len(revs):
            mismatch.append(sid)
        if not cap or len(ok_revs) < int(min_reviewers):
            unverified.append(sid)
            continue
        totals = [sum(float(v) for v in r.get("scores", {}).values()) for r in ok_revs.values()]
        per[sid] = {"score": round(sum(totals) / len(totals), 2), "reviewers": sorted(ok_revs)}
    coverage = {"evaluated": len(per), "discovered": len(screens),
                "pct": round(100.0 * len(per) / len(screens), 1) if screens else 0.0}
    out = {"product": product, "commit_sha": sha, "screens": per, "coverage": coverage, "unverified": unverified,
           "fingerprint_mismatch": mismatch, "min_reviewers": int(min_reviewers)}
    if unverified or not screens:
        out["status"] = "PARTIAL"
        return out
    pol = design_review_policy() or {}
    total = round(sum(v["score"] for v in per.values()) / len(per), 2)
    out["score"] = total
    pass_score = pol.get("pass_score")
    if isinstance(pass_score, (int, float)) and not isinstance(pass_score, bool):
        out["status"] = "PASS" if total >= pass_score else "FAIL"
    else:
        out["status"] = "SCORED"   # 합격선 미선언 = 판정 없음
    out["rubric_status"] = pol.get("approval") or ""
    return out


def trigger_state(done, total, runnable: bool = False, pct: float | None = None) -> dict:
    """시작 판정 — 진행률 pct%↑ = REVIEW_DUE · 화면이 뜨면 EARLY_OK · 분모 없음 = UNKNOWN · 그 밖 NOT_YET (출력만)."""
    if total is None or done is None or total <= 0:
        return {"state": "EARLY_OK" if runnable else "UNKNOWN", "progress": None,
                "reason": "진행률 분모 없음" + (" · 화면 실행 가능" if runnable else "")}
    prog = round(100.0 * done / total, 1)
    if pct is not None and prog >= pct:
        return {"state": "REVIEW_DUE", "progress": prog, "reason": f"진행률 {prog}% ≥ {pct}%"}
    if runnable:
        return {"state": "EARLY_OK", "progress": prog, "reason": "화면 실행 가능 — 조기 검토 가능"}
    if pct is None:
        return {"state": "UNKNOWN", "progress": prog, "reason": "선언 파일 design_review.trigger_pct 없음"}
    return {"state": "NOT_YET", "progress": prog, "reason": f"진행률 {prog}% < {pct}%"}


# ── R800 화면 종류 판별 — 폴더 이름·경로·포트가 아니라 파일 내용(의존성·프로젝트 설정·화면 코드)만 근거로 쓴다
_DISCOVER_MAX_FILES = 20000
_DISCOVER_MAX_BYTES = 256 * 1024
_NPM_SURFACE = {   # package.json 의존성 이름 → 화면 종류
    "mobile": {"react-native", "expo", "@ionic/core", "@capacitor/core"},
    "pc": {"electron", "@tauri-apps/api", "nw"},
    "web": {"react-dom", "vue", "svelte", "@angular/core", "next", "nuxt", "preact", "solid-js", "astro", "jquery", "lit"},
}
_WEB_SUFFIX = {".cshtml", ".razor", ".aspx", ".ascx", ".jsp", ".vue", ".svelte", ".erb", ".jinja", ".jinja2"}
_CSS_SUFFIX = {".css", ".scss", ".less"}   # JavaFX 도 쓰므로 다른 화면 근거가 없을 때만 웹으로 본다
_DOC_SUFFIX = {".docx", ".pptx", ".xlsx", ".pdf"}
_CODE_SUFFIX = {".py", ".js", ".mjs", ".cjs", ".ts", ".cs", ".vb", ".java", ".php", ".sql", ".sh", ".ps1", ".bat"}
_NO_RULE_SUFFIX = {".kt", ".go", ".rs", ".rb", ".swift", ".dart", ".cpp", ".c", ".m", ".pas", ".frm", ".scala", ".groovy", ".fs", ".lua", ".r", ".pl", ".clj", ".ex", ".hs", ".erl", ".jl", ".nim", ".zig", ".cob", ".cbl", ".tcl", ".hta"}   # 화면 판별 규칙이 없는 언어 — 화면 근거가 안 보여도 없음으로 단정하지 않는다
# 화면과 무관하다고 아는 파일 — 이 밖의 종류가 하나라도 있으면 «화면 없음»으로 단정하지 않는다 (모르는 화면 형식을 하나씩 적어 막을 수는 없다)
_PLAIN_SUFFIX = {".md", ".txt", ".rst", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env", ".properties", ".lock", ".csv", ".tsv", ".log", ".sln", ".pyi", ".pyc",
                 ".gitignore", ".gitattributes", ".editorconfig", ".dockerignore", ".db", ".sqlite", ".parquet", ".zip", ".gz", ".pem", ".example", ".sample"}
_PLAIN_NAME = {"dockerfile", "makefile", "license", "notice", "procfile", "readme", "changelog", "codeowners", ".env"}
_RX_HTML = re.compile(r"<!doctype html|<html[\s>]", re.I)
_RX_TAG = re.compile(r"</?(?:html|body|div|form|table|h[1-6]|input|button|p|ul|span)\b[^<>]*>", re.I)
# 화면·문서일 수 있다는 단서 — 이것만으로 종류를 정하지는 않지만, 있으면 «화면 없음»으로 단정하지 않는다
_RX_HINT = re.compile(r"text/html|\b(?:mshta|wscript|zenity|kdialog|yad|whiptail|osascript|out-gridview|tkinter|pygame|pyglet|arcade|webview|dearpygui|flet|gtk|qt|swing|javafx|swt|winforms|wpf|avalonia|presentationframework|system\.windows|windll|user32|curses|textual|matplotlib"
                      r"|docx\w*|pptx\w*|xlsx\w*|openpyxl|exceljs|epplus|officeopenxml|openxml|closedxml|npoi|poi|itext\w*|pdf\w*|jspdf|reportlab|puppeteer|jasper\w*)\b", re.I)
_TEST_DIRS = {"test", "tests", "__tests__", "fixtures", "testdata", "spec"}   # 시험 자료 — 그 안의 화면 파일은 단서로만 쓴다
_RX_PY_WEB = re.compile(r"(?m)^[ \t]*(?:import|from)\s+(?:flask|fastapi|django|starlette|streamlit|gradio|dash|nicegui|http\.server|aiohttp\.web|bottle|tornado)\b|^[ \t]*from\s+aiohttp\s+import\s+[^\n]*\bweb\b")
_RX_PY_WEB_UI = re.compile(r"(?m)^[ \t]*(?:import|from)\s+(?:streamlit|gradio|dash|nicegui)\b|\bHTMLResponse\b|\brender_template|\bTemplateResponse\b|text/html|\breturn\s+[fr]{0,2}['\"]{1,3}\s*<[a-zA-Z!]")
_SRC_RULES = {   # 확장자 → [(화면 종류, 코드 모양)]
    ".py": [("pc", re.compile(r"(?m)^[ \t]*(?:import|from)\s+(?:tkinter|customtkinter|PyQt[56]|PySide[26]|wx|kivy)\b")),
            ("document", re.compile(r"(?m)^[ \t]*(?:import|from)\s+(?:reportlab|xlsxwriter|fpdf|weasyprint)\b|(?s:^[ \t]*(?:import|from)\s+(?:docx|pptx)\b.*?([\w.]+)\s*=\s*(?:\w+\.)?(?:Document|Presentation)\(.*\b\1\.save\()|\bopenpyxl\.Workbook\(|import\s+Workbook\b"))],
    ".java": [("pc", re.compile(r"(?m)^[ \t]*import\s+(?:static\s+)?(?:javax\.swing|java\.awt|javafx)\."))],
    ".cs": [("pc", re.compile(r"(?m)^[ \t]*using\s+System\.Windows(?:\.Forms|\.Controls)?\s*;|:\s*(?:System\.Windows\.Forms\.)?Form\b"))],
    ".vb": [("pc", re.compile(r"(?i)\bInherits\s+System\.Windows\.Forms\.Form\b"))],
    ".php": [("web", _RX_TAG)],
    ".ps1": [("pc", re.compile(r"(?i)(?:New-Object\s+|\[)(?:System\.)?Windows\.(?:Forms\.Form\b|Window\b)|\bXamlReader\]::"))],
}
_SRC_RULES.update({k: [("web", re.compile(r"\bres\.render\(|\bres\.sendFile\([^;\n]*\.html|text/html|\bdocument\.(?:getElementById|querySelector|createElement|body)\b"))] for k in (".js", ".mjs", ".cjs", ".ts")})


# 불러오는 부품 — 화면과 무관하다고 아는 것과 폴더 안의 자기 코드 말고 다른 것이 있으면 «화면 없음»으로 단정하지 않는다 (화면 라이브러리를 하나씩 적어 막을 수는 없다)
_PY_UI_STD = {"tkinter", "turtle", "turtledemo", "curses", "idlelib", "webbrowser"}
_PY_PLAIN = {"requests", "httpx", "urllib3", "numpy", "pandas", "scipy", "pydantic", "sqlalchemy", "fastapi", "starlette", "uvicorn", "yaml", "dotenv", "pytest", "psycopg2", "pymysql", "pyodbc", "redis", "celery", "boto3", "anthropic", "openai", "tqdm", "dateutil", "pytz", "cryptography", "jwt"}
_JS_PLAIN = {"fs", "path", "os", "http", "https", "url", "util", "crypto", "events", "stream", "buffer", "child_process", "net", "tls", "zlib", "readline", "assert", "process", "timers", "worker_threads", "querystring", "express", "axios", "dotenv", "pg", "mysql2", "redis", "zod", "lodash", "jest", "vitest", "typescript"}
_NET_PLAIN = ("System", "Microsoft.Extensions", "Microsoft.EntityFrameworkCore", "Microsoft.Data", "Microsoft.AspNetCore", "Newtonsoft.Json", "Dapper", "Xunit", "Serilog")
_JAVA_PLAIN = ("java", "javax.sql", "javax.persistence", "jakarta.persistence", "org.slf4j", "org.junit", "com.fasterxml.jackson", "lombok")
_RX_IMPORT = {
    ".py": re.compile(r"(?m)^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import|import[ \t]+([^\n#;]+))"),
    ".cs": re.compile(r"(?m)^[ \t]*(?:global\s+)?using\s+(?:static\s+)?(?:\w+\s*=\s*)?([\w.]+)\s*;"),
    ".vb": re.compile(r"(?mi)^[ \t]*Imports\s+([\w.]+)"),
    ".java": re.compile(r"(?m)^[ \t]*import\s+(?:static\s+)?([\w.]+)"),
    ".php": re.compile(r"(?m)^[ \t]*use\s+([\w\\]+)"),
}
_RX_IMPORT.update({k: re.compile(r"(?:\brequire\(\s*|\bfrom\s*|\bimport\s*\(?\s*)['\"]([^'\"\n]+)['\"]") for k in (".js", ".mjs", ".cjs", ".ts")})
_RX_OWN = {".cs": r"(?m)^[ \t]*namespace\s+([\w.]+)", ".vb": r"(?mi)^[ \t]*Namespace\s+([\w.]+)", ".java": r"(?m)^[ \t]*package\s+([\w.]+)", ".php": r"(?m)^[ \t]*namespace\s+([\w\\]+)"}


# 서버나 앱을 띄우는 스크립트 — 설치·빌드만 하는 것은 실행 방법이 아니다
_RX_LAUNCH = re.compile(r"(?im)^(?![ \t]*(?:#|rem\b|::|echo\b|write-)).*?(?:\s-jar\s|\bnpm(?:\.cmd)?\s+(?:start|run\s+(?:dev|start|serve|preview))\b|\bdotnet\s+run\b|\b(?:uvicorn|gunicorn|waitress-serve|streamlit\s+run|flask\s+run|iisexpress)\b|\bhttp\.server\b|spring-boot:run|\bbootRun\b)")
_RX_PY_BLOCK = re.compile(r"(\"\"\"|\'\'\')[\s\S]*?\1")   # 여러 줄 글 — 그 안의 import 는 실행되는 코드가 아니다
_RX_PORT = re.compile(r"(?m)^server\.port\s*[=:]\s*(?:\$\{\w+:)?(\d{2,5})|^server:\s*\n(?:[ \t]+[^\n]*\n)*?[ \t]+port:\s*(?:\$\{\w+:)?(\d{2,5})")   # Spring 설정의 포트 (환경 변수 기본값 포함)


# 코드에 적힌 화면 크기 — 화면을 만드는 자리에 적힌 것만 (그림·표의 크기는 보지 않는다)
_RX_SIZE = re.compile(r"\bviewport\s*[:=]\s*\{\s*['\"]?width['\"]?\s*:\s*(\d{2,5})\s*,\s*['\"]?height['\"]?\s*:\s*(\d{2,5})|\bBrowserWindow\(\s*\{[^{}]*?\bwidth\s*:\s*(\d{2,5})\s*,\s*height\s*:\s*(\d{2,5})"
                      r"|\bClientSize\s*=\s*new\s+(?:System\.Drawing\.)?Size\(\s*(\d{2,5})\s*,\s*(\d{2,5})|\.geometry\(\s*['\"](\d{2,5})x(\d{2,5})")


def _under(name: str, tops) -> bool:
    return any(name == t or name.startswith((t + ".", t + "\\")) for t in tops)


def _unknown_imports(suf: str, text: str) -> list:
    """화면과 무관하다고 알지 못하는 부품 이름 — 폴더 안의 자기 코드인지는 부르는 쪽이 가린다."""
    rx = _RX_IMPORT.get(suf)
    if not rx:
        return []
    got = [g for m in rx.finditer(text) for g in m.groups() if g]
    if suf == ".py":
        tops = {re.split(r"[.\s]", x.strip())[0] for g in got for x in g.split(",")} - {""}
        return sorted(t for t in tops if t in _PY_UI_STD or not (t in sys.stdlib_module_names or t in _PY_PLAIN))
    if suf in (".js", ".mjs", ".cjs", ".ts"):
        return sorted({g for g in got if not g.startswith((".", "node:")) and g.split("/")[0] not in _JS_PLAIN})
    plain = _JAVA_PLAIN if suf == ".java" else _NET_PLAIN if suf in (".cs", ".vb") else ()
    return sorted({g for g in got if not _under(g, plain) or _under(g, ("System.Windows", "java.awt"))})


def _read_text(p: Path, cut: list | None = None) -> str:
    """앞부분을 글로 읽는다 — UTF-16(옛 Visual Studio 프로젝트)은 BOM 으로 알아본다. 다 못 읽었으면 cut 에 남긴다."""
    with open(p, "rb") as f:
        raw = f.read(_DISCOVER_MAX_BYTES)
        if cut is not None and f.read(1):
            cut.append(p)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw[:len(raw) // 2 * 2].decode("utf-16", "replace")
    return raw.decode("utf-8-sig", "replace")


def _capture_tool(kind: str, docx: bool = False) -> str:
    """그 화면을 찍을 기존 도구 — 없으면 BLOCKED (새로 설치하지 않는다)."""
    import importlib.util
    if kind == "web":
        return "playwright" if importlib.util.find_spec("playwright") else "BLOCKED"
    if kind == "pc":
        return "capture-window.ps1" if os.name == "nt" and Path(__file__).with_name("capture-window.ps1").is_file() else "BLOCKED"
    if kind == "document" and docx and os.name == "nt" and Path(__file__).with_name("verify-docx-visual.py").is_file() and importlib.util.find_spec("win32com") and importlib.util.find_spec("fitz"):
        import winreg
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Word.Application"))
            return "verify-docx-visual.py (docx 만)"
        except OSError:
            pass
    return "BLOCKED"


def discover_surfaces(folder: str) -> dict:
    """폴더 안의 실제 파일로 화면 종류를 찾는다 (읽기만 · 실행·접속 없음).
    FOUND = 하나 이상 찾음 (찾은 것 말고 더 있을 수 있으면 other_surfaces = UNKNOWN) · SKIP = 볼 수 있는 소스를 다 봤는데 화면 근거가 없음 ·
    UNKNOWN = 폴더 없음 · 소스 없음 · 읽지 못했거나 앞부분만 읽은 파일, 판별 규칙 없는 언어, 종류를 정할 수 없는 화면·문서 단서(hints)나 처음 보는 종류의 파일·부품이 있음, 결과물 폴더를 건너뜀 · 파일이 너무 많아 다 못 봄.
    run_status·viewport 가 UNKNOWN 이면 실행 방법·화면 크기를 찾지 못한 것이다 (DECLARED = 코드에 적힌 크기 viewport_sizes 만 있음).
    문서 = 문서를 만드는 코드가 있거나, 소스 없이 문서 파일만 있는 폴더 (자료로 놓인 xlsx·pdf 는 doc_files 로만 알린다)."""
    root = Path(folder)
    found: dict = {}
    run: list = []
    urls: set = set()
    sizes: set = set()
    unread: list = []
    skipped: list = []
    hints: list = []
    tally: list = []
    docs: list = []
    jsx: list = []
    css: list = []
    own: dict = {}   # 확장자별 자기 코드 이름 — 파이썬 폴더 이름이 다른 언어의 외부 부품을 가리지 않게
    parts: list = []
    pkg_kinds: dict = {}
    responsive = docx = False   # docx = 워드 문서가 근거에 있음 (찍을 도구가 워드용뿐이다)
    if not root.is_dir():
        return {"status": "UNKNOWN", "reason": "폴더 없음", "surfaces": {}, "other_surfaces": "UNKNOWN", "capture": {}, "run": [], "run_status": "UNKNOWN", "urls": [], "viewport": "UNKNOWN", "viewport_sizes": [],
                "unread": [], "hints": [], "skipped_dirs": [], "doc_files": [], "complete": False}
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    try:
        from tech_discovery import _SKIP_DIRS, _is_junction
    finally:
        sys.path.pop(0)

    def add(kind: str, rel: str) -> None:
        if _TEST_DIRS & set(Path(rel.lower()).parts[:-1]):
            hints.append(rel)
            return
        tally.append(kind)
        found.setdefault(kind, [])
        if len(found[kind]) < 5:
            found[kind].append(rel)

    seen = code = no_rule = doc_run = 0   # doc_run = 문서만 만드는 실행 (화면을 띄우는 방법이 아니다)
    truncated = False
    for dp, dns, fns in os.walk(root, onerror=lambda e: unread.append(str(e.filename))):
        keep = []
        for d in sorted(dns):
            q = Path(dp) / d
            if d.startswith(".") or d in _SKIP_DIRS or (q / "pyvenv.cfg").exists() or (d == "plugins" and (q / "exec_orch").is_dir()):
                if d in ("build", "target", "dist", "bin", "obj"):   # 보통 결과물이지만 소스일 수도 있어 건너뛴 사실을 알린다
                    skipped.append(q.relative_to(root).as_posix())
            elif not (q.is_symlink() or _is_junction(str(q))):   # 폴더 밖으로 나가는 연결은 이 솔루션이 아님
                keep.append(d)
        dns[:] = keep
        for fn in sorted(fns):
            seen += 1
            if seen > _DISCOVER_MAX_FILES:
                truncated = True
                break
            p = Path(dp) / fn
            rel, suf, low = p.relative_to(root).as_posix(), p.suffix.lower(), fn.lower()
            code += suf in _CODE_SUFFIX
            no_rule += suf in _NO_RULE_SUFFIX
            if suf == ".py":
                own.setdefault(suf, set()).update((p.stem, *Path(rel).parts[:-1]))
            if suf in _WEB_SUFFIX:
                add("web", rel)
                try:
                    responsive = responsive or "width=device-width" in _read_text(p).replace(" ", "")
                except OSError as e:
                    unread.append(f"{rel}: {type(e).__name__}")
            elif suf in _CSS_SUFFIX:
                css.append(rel)
                try:
                    responsive = responsive or bool(re.search(r"@media[^{]*\b(?:max|min)-width|@media[^{]*\bwidth\s*[<>]", _read_text(p)))
                except OSError as e:
                    unread.append(f"{rel}: {type(e).__name__}")
            elif suf in _DOC_SUFFIX:
                docs.append(rel)
            elif suf in (".tsx", ".jsx"):
                jsx.append(rel)
            elif low in ("androidmanifest.xml", "project.pbxproj"):
                add("mobile", rel)
            elif re.fullmatch(r"application(-\w+)?\.(?:ya?ml|properties)", low):
                try:
                    urls |= {f"http://localhost:{a or b}" for a, b in _RX_PORT.findall(_read_text(p).replace("\r\n", "\n"))}
                except OSError as e:
                    unread.append(f"{rel}: {type(e).__name__}")
            elif low in ("package.json", "launchsettings.json", "pubspec.yaml") or suf in _CODE_SUFFIX or suf in _NO_RULE_SUFFIX or suf in (".html", ".htm", ".xaml", ".csproj", ".vbproj", ".props", ".cmd"):
                try:
                    cut: list = []
                    text = _read_text(p, cut)
                    before = len(tally)
                    if low == "package.json":
                        j = json.loads(text)
                        deps = {**(j.get("dependencies") or {}), **(j.get("devDependencies") or {})}
                        kinds = {k for k, names in _NPM_SURFACE.items() if names & set(deps)}
                        pkg_kinds[Path(rel).parent.as_posix()] = kinds
                        for kind in kinds:
                            add(kind, rel)
                        parts += [(rel, n) for n in sorted(j.get("dependencies") or {}) if n.split("/")[0] not in _JS_PLAIN]   # 코드에서 안 불러도 실행 명령일 수 있다
                        run += [f"{rel}: npm run {k}" for k in (j.get("scripts") or {}) if k.split(":")[-1] in ("dev", "start", "serve", "preview")]
                    elif low == "launchsettings.json":
                        for prof in (json.loads(text).get("profiles") or {}).values():
                            urls |= {u.strip() for u in str(prof.get("applicationUrl") or "").split(";") if u.strip()}
                    elif low == "pubspec.yaml":
                        if re.search(r"(?m)^\s+sdk:\s*flutter\b", text):
                            add("mobile", rel)
                            run.append(f"{rel}: flutter run")
                    elif suf in (".csproj", ".vbproj", ".props"):
                        maui = re.search(r"<UseMaui>\s*true", text, re.I)
                        if maui or re.search(r"<UseWPF>\s*true|<UseWindowsForms>\s*true|<OutputType>\s*WinExe|Include=\"(?:System\.Windows\.Forms|PresentationFramework)\b", text, re.I):
                            add("pc", rel)
                        if maui:
                            add("mobile", rel)
                        if "Microsoft.NET.Sdk.Web" in text or (len(tally) > before and not maui and suf != ".props" and re.search(r"<Project\s[^>]*\bSdk\s*=", text)):   # 옛 형식 프로젝트는 dotnet run 이 안 된다
                            run.append(f"{rel}: dotnet run --project {rel}")
                    elif suf == ".xaml":
                        add("mobile" if "xamarin.com/schemas" in text else "pc", rel)
                    elif suf in (".html", ".htm"):
                        if _RX_TAG.search(text) or "{%" in text:
                            add("web", rel)
                            responsive = responsive or "width=device-width" in text.replace(" ", "")
                        else:
                            hints.append(rel)
                    else:
                        sizes |= {"x".join(g for g in m.groups() if g) for m in _RX_SIZE.finditer(text)}
                        body = _RX_PY_BLOCK.sub("''", text) if suf == ".py" else text
                        if suf in (".bat", ".cmd", ".ps1", ".sh") and not _TEST_DIRS & set(Path(rel.lower()).parts[:-1]) and _RX_LAUNCH.search(text):
                            run.append(f"{rel}: {rel}")
                        for kind, rx in _SRC_RULES.get(suf, ()):
                            if rx.search(body):
                                add(kind, rel)
                                docx = docx or (kind == "document" and bool(re.search(r"(?m)^[ \t]*(?:import|from)\s+docx\b", text)))
                        if suf == ".py" and _RX_PY_WEB.search(text) and (_RX_HTML.search(text) or _RX_PY_WEB_UI.search(text)):
                            add("web", rel)
                            urls |= {f"http://localhost:{n}" for n in re.findall(r"\bport\s*=\s*(\d{2,5})\b", text)}
                        if suf in (".js", ".mjs", ".cjs", ".ts"):
                            urls |= {f"http://localhost:{n}" for n in re.findall(r"\.listen\(\s*(\d{2,5})\b" + (r"|\bport\s*:\s*(\d{2,5})\b" if low.startswith(("vite.config", "webpack.config", "vue.config")) else ""), text) for n in ([n] if isinstance(n, str) else n) if n}
                        if suf == ".py" and len(tally) > before and re.search(r"(?m)^if\s+__name__\s*==", text):
                            run.append(f"{rel}: python {rel}")
                            doc_run += set(tally[before:]) == {"document"}
                        if suf in _RX_OWN:
                            own.setdefault(suf, set()).update(re.findall(_RX_OWN[suf], text))
                        parts += [(rel, n) for n in _unknown_imports(suf, text)]
                        if suf in _NO_RULE_SUFFIX and (_RX_HTML.search(text) or "text/html" in text):
                            add("web", rel)
                    if len(tally) == before and suf not in (".html", ".htm") and (_RX_HINT.search(text) or _RX_TAG.search(text)):
                        hints.append(rel)
                    if cut and len(tally) == before:
                        unread.append(f"{rel}: 앞 {_DISCOVER_MAX_BYTES // 1024}KB만 봄")
                except (OSError, ValueError, AttributeError, TypeError, RecursionError) as e:
                    unread.append(f"{rel}: {type(e).__name__}")
            elif suf not in _PLAIN_SUFFIX and low not in _PLAIN_NAME and low not in _PLAIN_SUFFIX:
                hints.append(rel)   # 처음 보는 종류의 파일
        if truncated:
            break
    for rel in jsx:   # 가장 가까운 package.json 이 모바일이면 그 화면 코드는 웹이 아님
        near = next((pkg_kinds[q.as_posix()] for q in Path(rel).parents if q.as_posix() in pkg_kinds), set())
        add("mobile" if "mobile" in near and "web" not in near else "web", rel)
    if css and not found:
        for rel in css:
            add("web", rel)
    hints += [f"{rel}: {n}" for rel, n in parts if not _under(n, own.get(Path(rel).suffix.lower(), ()))]
    if docs and not found and not code and not no_rule:
        for rel in docs:
            add("document", rel)
            docx = docx or rel.lower().endswith(".docx")
    others = "UNKNOWN" if hints or no_rule or skipped or unread or truncated else "NONE"
    if found:
        status, reason = "FOUND", "화면 근거 있음" + (" · 다른 종류의 화면이 더 있는지는 단정할 수 없음" if others == "UNKNOWN" else "")
    elif truncated:
        status, reason = "UNKNOWN", f"파일 {_DISCOVER_MAX_FILES}개까지만 봄"
    elif unread:
        status, reason = "UNKNOWN", "다 읽지 못한 파일이 있어 화면 없음으로 단정할 수 없음"
    elif hints:
        status, reason = "UNKNOWN", f"화면이나 문서일 수 있는 단서가 있음: {hints[0]}"
    elif no_rule:
        status, reason = "UNKNOWN", "화면 판별 규칙이 없는 언어의 소스가 있음"
    elif skipped:
        status, reason = "UNKNOWN", f"결과물로 보고 건너뛴 폴더가 있음: {skipped[0]}"
    elif not code:
        status, reason = "UNKNOWN", "소스 파일을 찾지 못함"
    else:
        status, reason = "SKIP", "화면 없음"
    return {"status": status, "reason": reason, "surfaces": found, "other_surfaces": others, "capture": {k: _capture_tool(k, docx) for k in found}, "run": run,
            "run_status": "FOUND" if len(run) > doc_run or (run and not set(found) - {"document"}) else "UNKNOWN" if set(found) - {"document"} or others == "UNKNOWN" else "NONE", "urls": sorted(urls),
            "viewport": "responsive" if responsive else "DECLARED" if sizes else "UNKNOWN", "viewport_sizes": sorted(sizes), "unread": unread, "hints": hints[:5], "skipped_dirs": skipped[:10], "doc_files": docs[:5],
            "complete": not truncated and not unread}


def _opt(argv: list, name: str, default=None):
    if name in argv:
        i = argv.index(name)
        if i + 1 >= len(argv):
            raise ValueError(f"{name} 값 없음")
        return argv[i + 1]
    return default


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def review_main(argv: list) -> int | None:
    """Q03 W6 명령 · 해당 명령이 아니면 None."""
    cmd = argv[0] if argv else ""
    if cmd not in ("trigger", "screens-add", "capture-record", "review-pack", "review-record", "score", "discover"):
        return None
    try:
        if cmd == "discover" and len(argv) >= 2:
            r = discover_surfaces(argv[1])
            _print(r)
            return 3 if r["status"] == "UNKNOWN" else 0
        if cmd == "trigger" and len(argv) >= 2:
            done, total = _opt(argv, "--done"), _opt(argv, "--total")
            pol = design_review_policy() or {}
            _print(trigger_state(int(done) if done is not None else None, int(total) if total is not None else None,
                                 "--runnable" in argv, pol.get("trigger_pct")))
            return 0
        if cmd == "screens-add" and len(argv) >= 2:
            kind, path = _opt(argv, "--kind"), _opt(argv, "--path")
            if not kind or path is None:
                raise ValueError("--kind 와 --path 필요")
            _print(add_screen(argv[1], kind, path, _opt(argv, "--url"), _opt(argv, "--file")))
            return 0
        if cmd == "capture-record" and len(argv) >= 4:
            sha = _opt(argv, "--sha")
            if not sha:
                raise ValueError("--sha <커밋> 필요")
            _print(record_capture(argv[1], argv[2], argv[3], sha, _opt(argv, "--viewport", "1440x900"),
                                  _opt(argv, "--state", "default"), "--masked" in argv))
            return 0
        if cmd == "review-pack" and len(argv) >= 2:
            sha = _opt(argv, "--sha")
            if not sha:
                raise ValueError("--sha <커밋> 필요")
            pack = build_pack(argv[1], sha)
            out = _pdir(argv[1]) / f"review-pack-{_safe(sha)}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(pack, ensure_ascii=False, indent=1), encoding="utf-8")
            _print(dict(pack, written=str(out)))
            return 0
        if cmd in ("review-record", "score"):
            pol = design_review_policy()
            if not pol or not pol.get("rubric"):
                print("평가 기준 없음 — 선언 파일 design_review.rubric 미선언 (미측정)")
                return 3
            errs = rubric_errors(pol["rubric"])
            if errs:
                print("평가 기준 오류: " + "; ".join(errs))
                return 3
            sha = _opt(argv, "--sha")
            if not sha:
                raise ValueError("--sha <커밋> 필요")
            if cmd == "review-record" and len(argv) >= 3:
                scores = json.loads(_opt(argv, "--scores") or "null")
                if not isinstance(scores, dict):
                    raise ValueError("--scores 는 JSON 객체")
                _print(record_review(argv[1], argv[2], sha, _opt(argv, "--by") or "", scores, pol["rubric"],
                                     _opt(argv, "--notes", "") or "", _opt(argv, "--asset-kind")))
                return 0
            if cmd == "score" and len(argv) >= 2:
                r = score_product(argv[1], sha, pol["rubric"], int(pol.get("min_reviewers") or 1))
                _print(r)
                return {"PASS": 0, "SCORED": 0, "UNMEASURED": 3, "ERROR": 3}.get(r["status"], 1)
    except (ValueError, OSError) as e:
        print(f"입력 오류: {e}")
        return 3
    print(__doc__)
    return 3


def main(argv: list) -> int:
    rv = review_main(argv)
    if rv is not None:
        return rv
    if len(argv) >= 2 and argv[:2] == ["baseline", "statusline"]:
        return cmd_baseline_statusline()
    if len(argv) >= 2 and argv[:2] == ["check", "statusline"]:
        return cmd_check_statusline()
    if len(argv) >= 3 and argv[0] == "image-baseline":
        return cmd_image_baseline(argv[1], argv[2])
    if len(argv) >= 3 and argv[0] == "image":
        try:
            th = float(argv[argv.index("--threshold") + 1]) if "--threshold" in argv else 0.02
        except (IndexError, ValueError):
            print("--threshold 값이 없거나 숫자가 아님")
            return 3
        return cmd_image(argv[1], argv[2], th)
    if len(argv) >= 3 and argv[0] == "unlock":
        return cmd_unlock(argv[1], " ".join(argv[2:]))
    if argv[:1] == ["violations"]:
        v = violations()
        print("미측정" if v is None else v)
        return 0
    print(__doc__)
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
