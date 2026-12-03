"""R375 71~72차 수직 기능 1 — 제품 분류 → 적용 지표 → WBS → dry-run (tech_discovery.classify_product·product_plan) 격리 fixture 시험."""
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import tech_discovery as td  # noqa: E402


def _w(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _snap(root: Path) -> dict:
    out = {}
    for dp, _, fns in os.walk(root):
        for f in fns:
            q = Path(dp) / f
            out[str(q.relative_to(root))] = hashlib.sha1(q.read_bytes()).hexdigest()
    return out


def _fixtures(tmp: Path) -> dict:
    web = tmp / "w"
    _w(web, "ui/package.json", json.dumps({"dependencies": {"react": "18"}}))           # 하위 폴더 manifest
    _w(web, "api/pom.xml", "<project><artifactId>spring-boot-starter-web</artifactId></project>")
    _w(web, "tools/gen.py", "import argparse\nif __name__ == '__main__':\n    argparse.ArgumentParser()\n")   # 웹 안 도구
    cli = tmp / "c"
    _w(cli, "pyproject.toml", "[project]\nname='x'\n[project.scripts]\nx='x:main'\n")
    _w(cli, "x.py", "def main():\n    pass\n")
    docs = tmp / "d"
    for i in range(4):
        _w(docs, f"guide{i}.md", "# 안내\n")
    lib = tmp / "l"
    _w(lib, "pyproject.toml", "[project]\nname='lib'\n")
    _w(lib, "lib.py", "def f():\n    return 1\n")
    mixed = tmp / "m"
    _w(mixed, "package.json", json.dumps({"dependencies": {"express": "4"}, "bin": {"m": "cli.js"}}))
    unknown = tmp / "u"
    _w(unknown, "a.dat", "x")
    return {"web": web, "cli": cli, "docs": docs, "library": lib, "mixed": mixed, "unknown": unknown}


def test_r375_71_classify_kinds_from_actual_structure(tmp_path):
    fx = _fixtures(tmp_path)
    got = {k: td.classify_product(str(p))["kind"] for k, p in fx.items()}
    assert got == {k: k for k in fx}, got
    w = td.classify_product(str(fx["web"]))
    assert "ui/package.json" in w["manifests"] and any("웹 제품 안 명령줄 도구" in e for e in w["evidence"])


def test_r375_71_plan_indicators_wbs_by_kind_and_denominator(tmp_path):
    fx = _fixtures(tmp_path)
    d = td.product_plan(str(fx["docs"]))
    ind = {i["id"]: i for i in d["indicators"]}
    assert ind["M03"]["applies"] is False and "실행 진입점 없는" in ind["M03"]["reason"]      # 문서형 = 응답 시간 비적용(사유)
    assert all(i["value"] in ("UNKNOWN", "N/A") for i in d["indicators"])                     # 점수 생성 X
    assert d["denominator"]["measured"] == 0 and d["denominator"]["total"] == 7
    ids = [x["id"] for x in d["wbs"]]
    assert "W5d" in ids and "W5a" not in ids and "W7" not in ids                               # 문서에 화면·설치 강제 X
    c = [x["id"] for x in td.product_plan(str(fx["cli"]))["wbs"]]
    assert "W5b" in c and "W5a" not in c                                                         # CLI 에 웹 UI 강제 X
    u = td.product_plan(str(fx["unknown"]))
    assert [x["id"] for x in u["wbs"]] == ["W1"] and {i["id"]: i["applies"] for i in u["indicators"]}["M07"] is False


def test_r375_71_dry_run_no_writes_idempotent_and_name_independent(tmp_path):
    fx = _fixtures(tmp_path)
    before = _snap(tmp_path)
    a = td.product_plan(str(fx["web"]))
    b = td.product_plan(str(fx["web"]))
    assert _snap(tmp_path) == before and a["writes"] == [] and a["dry_run"] is True             # 대상 변경 없음
    assert {k: v for k, v in a.items() if k != "classification"} == {k: v for k, v in b.items() if k != "classification"}
    renamed = tmp_path / "완전히-다른-제품명"
    fx["web"].rename(renamed)                                                                    # 제품명·폴더명 하드코딩 X
    c = td.product_plan(str(renamed))
    assert c["classification"]["kind"] == a["classification"]["kind"] and c["wbs"] == a["wbs"]


def test_r375_71_user_override_conflict_and_exclude(tmp_path):
    fx = _fixtures(tmp_path)
    _w(fx["cli"], ".claude/product-profile.json", json.dumps({"kind": "web", "indicators": {"exclude": ["M04"]}}))
    c = td.classify_product(str(fx["cli"]))
    assert c["kind"] == "web" and c["observed_kind"] == "cli" and "conflict" in c               # override 사용 · 관측 보존
    d = td.product_plan(str(fx["cli"]))
    m4 = {i["id"]: i for i in d["indicators"]}["M04"]
    assert m4["applies"] is False and "override" in m4["reason"]
    _w(fx["cli"], ".claude/product-profile.json", "{깨진 json")
    assert td.classify_product(str(fx["cli"]))["kind"] == "cli"                                  # 깨진 override = 무시(관측)
    _w(fx["cli"], ".claude/product-profile.json", json.dumps({"kind": "rocket"}))
    assert td.classify_product(str(fx["cli"]))["kind"] == "cli"                                  # 허용 밖 값 = 무시
    assert td.product_plan(str(tmp_path / "없음"))["ok"] is False
