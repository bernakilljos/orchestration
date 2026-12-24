#!/usr/bin/env python3
"""정본 대조 검사 (SoT drift) — 코드 상수가 정본(공식 문서 사본·내부 정본 모듈)과 어긋났는지 찾아 개선 후보로 올린다.

12-23 사용자 «새로 찾아 고친 결함을 수시로 찾아서 해결 · 자동개선 장치 보강»:
  기존 자동 개선 장치(self_healing = 실패한 작업 · improvement_db = 성능 비율 · weekly-audit = 중복 파일)는
  «틀린 값» 을 못 잡았다 — 단가표(1시간 캐시 쓰기 누락·sonnet-5-5 읽기 2배)와 record_call 예비 표(1000배 오차)는
  시험이 실패하지 않아 몇 달간 그대로였다.
검사:
  1. lib/pricing.py ↔ config/official-pricing.json (공식 페이지 사본 · 본문에서 읽은 값만)
  2. 소비자 함수(config consumers) 결과 ↔ 정본 pricing.estimate_cost (내부 중복 표가 따로 놀지 않는지)
  3. 사본 신선도 — checked_at 이 max_age_days 보다 오래되면 «다시 읽기 필요» (사본 자체가 낡는 것)
  4. 사본에 없는 코드 모델 = «미검증» (어긋남 아님 · 맞다고 치지도 않음)
결과: 어긋남·낡음은 tech_discovery.register_signals 로 기존 개선 후보 목록(tech_candidates)에 올린다 (같은 코드 판 = 한 번만).
사용: python -X utf8 .claude/scripts/sot-drift-check.py [--json] [--no-register]
종료 코드: 0 어긋남 없음 · 1 어긋남·낡음 있음 · 3 실행 불가
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import importlib
import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / ".claude" / "scripts" / "lib"
CFG = ROOT / ".claude" / "config" / "official-pricing.json"
FIELDS = ("input", "output", "cache_write", "cache_write_1h", "cache_read")
TOL = 1e-9


def _load_cfg(path: Path = CFG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _code_sha(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    except OSError:
        return ""


def check(cfg: dict, today: _dt.date | None = None, pricing_mod=None) -> dict:
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    pr = pricing_mod or importlib.import_module("pricing")
    drifts, unverified = [], []
    for model, want in (cfg.get("models") or {}).items():
        have = pr.PRICING.get(model) or (pr.rates_for(model) if hasattr(pr, "rates_for") else None)
        if not have:
            drifts.append({"kind": "missing_model", "model": model, "field": "*", "code": None, "official": want})
            continue
        for f in FIELDS:
            if f not in want:
                continue
            got = have.get(f)
            if got is None or abs(float(got) - float(want[f])) > TOL:
                drifts.append({"kind": "value", "model": model, "field": f, "code": got, "official": want[f]})
    for model in sorted(pr.PRICING):
        if model.startswith("claude-") and model not in (cfg.get("models") or {}):
            unverified.append(model)
    consumers = []
    for c in cfg.get("consumers") or []:
        mod_name = Path(c["module"]).stem
        try:
            mod = importlib.import_module(mod_name)
            fn = getattr(mod, c["func"])
        except Exception as e:  # noqa: BLE001
            consumers.append({"module": c["module"], "func": c["func"], "ok": False, "error": f"{type(e).__name__}: {e}"})
            continue
        bad = []
        for model in cfg.get("models") or {}:
            args = (model, 1_000_000, 200_000, 300_000, 100_000)
            try:
                got, want = fn(*args), pr.estimate_cost(*args)
            except Exception as e:  # noqa: BLE001
                bad.append({"model": model, "error": f"{type(e).__name__}: {e}"})
                continue
            if got is None or abs(float(got) - float(want)) > 1e-6:
                bad.append({"model": model, "consumer": got, "sot": want})
        consumers.append({"module": c["module"], "func": c["func"], "ok": not bad, "mismatch": bad})
        for b in bad:
            drifts.append({"kind": "consumer", "model": b["model"], "field": f"{c['module']}:{c['func']}",
                           "code": b.get("consumer"), "official": b.get("sot"), "error": b.get("error")})
    today = today or _dt.date.today()
    stale = None
    try:
        age = (today - _dt.date.fromisoformat(str(cfg.get("checked_at")))).days
        if age > int(cfg.get("max_age_days") or 30):
            stale = {"checked_at": cfg.get("checked_at"), "age_days": age, "source_url": cfg.get("source_url")}
    except (TypeError, ValueError):
        stale = {"checked_at": cfg.get("checked_at"), "age_days": None, "source_url": cfg.get("source_url")}
    return {"drifts": drifts, "unverified_models": unverified, "consumers": consumers, "stale": stale,
            "source_url": cfg.get("source_url"), "checked_at": cfg.get("checked_at")}


def to_signals(res: dict) -> list[dict]:
    """register_signals 입력 — env·version_sha 필수 (같은 코드 판·같은 어긋남 = 한 번만 등록)."""
    env = f"{platform.system()}-py{sys.version_info.major}.{sys.version_info.minor}"
    sha = _code_sha(LIB / "pricing.py") + ":" + _code_sha(CFG)
    sig = []
    for d in res["drifts"]:
        ratio = None
        try:
            ratio = round(float(d["code"]) / float(d["official"]), 4) if d.get("code") is not None and float(d["official"]) else None
        except (TypeError, ValueError, ZeroDivisionError):
            ratio = None
        sig.append({"kind": f"sot_drift:pricing:{d['kind']}", "task_type": f"{d['model']}.{d['field']}",
                    "env": env, "version_sha": sha, "ratio": ratio, "detail": d})
    if res.get("stale"):
        sig.append({"kind": "sot_drift:pricing:snapshot_stale", "task_type": "official-pricing.json",
                    "env": env, "version_sha": sha, "ratio": None, "detail": res["stale"]})
    return sig


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="정본 대조 검사 (단가표)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-register", action="store_true", help="개선 후보 등록 안 함 (조회만)")
    a = ap.parse_args(argv)
    try:
        res = check(_load_cfg())
    except (OSError, ValueError) as e:
        print(f"[sot-drift] 실행 불가 — {type(e).__name__}: {e}")
        return 3
    sig = to_signals(res)
    if sig and not a.no_register:
        try:
            import tech_discovery
            res["registered"] = tech_discovery.register_signals(sig, "sot-drift-check")
        except Exception as e:  # noqa: BLE001
            res["registered"] = {"error": f"{type(e).__name__}: {e}"}
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    else:
        print(f"[sot-drift] 단가표 ↔ 공식 사본({res['checked_at']}) 어긋남 {len(res['drifts'])}건 · "
              f"미검증 모델 {len(res['unverified_models'])}개 · 사본 {'낡음' if res['stale'] else '신선'}")
        for d in res["drifts"][:30]:
            print(f"  어긋남 {d['model']}.{d['field']}: 코드 {d['code']} ≠ 정본 {d['official']}")
        if res["unverified_models"]:
            print("  미검증(사본에 없음): " + ", ".join(res["unverified_models"]))
        if res["stale"]:
            print(f"  사본 다시 읽기 필요: {res['source_url']} (확인 {res['checked_at']})")
        reg = res.get("registered") or {}
        if reg:
            print(f"  개선 후보: 새로 {len(reg.get('added') or [])} · 이미 있음 {len(reg.get('known') or [])}"
                  + (f" · 등록 실패 {reg['error']}" if reg.get("error") else ""))
    return 1 if (res["drifts"] or res["stale"]) else 0


if __name__ == "__main__":
    sys.exit(main())
