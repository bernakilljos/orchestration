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
    assert [x["id"] for x in u["wbs"]] == ["W1", "W9"] and "형태 미확인" in u["wbs"][1]["step"]   # 83차: 미판정 해소 단계
    assert all(i["applies"] is None and i["status"] == "미판정" for i in u["indicators"])      # 81차: 미판정 ≠ 확정 비적용
    assert u["denominator"]["undecided"] == 7 and u["denominator"]["applicable"] == 0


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


def test_r375_81_manifest_types_override_types_and_code_only_server(tmp_path):
    """81차 P1: 배열·null package.json · 숫자 exclude = 예외 없이 근거 기록 · 서버 코드만 있는 대상 = web (종전 정규식에 백스페이스 바이트가 들어가
    fastapi·flask·Spring 표기를 못 잡음) · 독립 라이선스 하위 패키지 = 동봉 도구로 판정 제외 · 코드 근거 웹 + 최상위 실행 스크립트 여럿 = mixed."""
    a = tmp_path / "arr"
    _w(a, "package.json", "[1, 2]")
    _w(a, "x.py", "print(1)\n")
    c = td.classify_product(str(a))
    assert c["ok"] and any("형식 오류" in e for e in c["evidence"])
    n = tmp_path / "null"
    _w(n, "package.json", "null")
    _w(n, ".claude/product-profile.json", json.dumps({"indicators": {"exclude": 7}}))
    assert td.product_plan(str(n))["ok"] is True                                   # 숫자 exclude = 무시 (예외 X)
    srv = tmp_path / "srv"
    _w(srv, "app/main.py", "from fastapi import FastAPI\napp = FastAPI()\n")
    assert td.classify_product(str(srv))["kind"] == "web"
    jv = tmp_path / "jv"
    _w(jv, "src/Ctl.java", "@RestController\nclass Ctl {}\n")
    assert td.classify_product(str(jv))["kind"] == "web"
    tool = tmp_path / "tool"
    _w(tool, "pyproject.toml", "[project]\nname='t'\n[project.scripts]\nt='t:main'\n")
    _w(tool, "vendor/ui/package.json", json.dumps({"dependencies": {"react": "18"}}))
    _w(tool, "vendor/ui/LICENSE", "MIT")
    c = td.classify_product(str(tool))
    assert c["kind"] == "cli" and c["scan"]["bundled"] == ["vendor/ui"]            # 동봉 웹 도구 = 제품 형태 아님
    kit = tmp_path / "kit"
    _w(kit, "dash.py", "import http.server\n")
    _w(kit, "a.bat", "@echo off\n")
    _w(kit, "b.ps1", "Write-Output 1\n")
    c = td.classify_product(str(kit))
    assert c["kind"] == "mixed" and any("웹 근거가 코드뿐" in e for e in c["evidence"])


def test_r375_81_scan_limit_disclosed_deterministic_and_bounded_read(tmp_path, monkeypatch):
    """81차 P1: 탐색 상한 도달·폴더 오류·읽기 실패를 결과에 공개 · 이름순 결정적 · 큰 파일은 앞부분만 읽는다."""
    r = tmp_path / "many"
    for i in range(30):
        _w(r, f"d{i:02d}/f.md", "# 문서\n")
    monkeypatch.setattr(td, "WALK_LIMIT", 10)
    a = td.classify_product(str(r))
    b = td.classify_product(str(r))
    assert a["scan"]["truncated"] is True and any("탐색 불완전" in e for e in a["evidence"])
    assert a == b                                                                    # 반복 결과 동일
    big = tmp_path / "big"
    _w(big, "pad.py", "#" * 200_000 + "\nfrom flask import Flask\n")                # 서버 import 가 읽기 한도 밖
    seen = []
    real = td._read_head

    def spy(f, limit=td.READ_LIMIT):
        seen.append(limit)
        return real(f, limit)
    monkeypatch.setattr(td, "_read_head", spy)
    assert td.classify_product(str(big))["kind"] != "web" and seen and max(seen) <= td.READ_LIMIT


def test_r375_82_bundled_decided_before_counting_and_declared_modules(tmp_path, monkeypatch):
    """82차 P1: 동봉 판정을 먼저 정한다 — 같은 폴더의 정렬상 앞선 서버 코드도 집계 X · 루트 manifest(workspaces)가 선언한 하위 모듈은
    자체 LICENSE 가 있어도 제품 · 탐색 불완전이면 «없어서 비적용» = 미판정 · override 명시 제외는 그대로 N/A."""
    t = tmp_path / "tool"
    _w(t, "pyproject.toml", "[project]\nname='t'\n[project.scripts]\nt='t:main'\n")
    _w(t, "vendor/aa_server.py", "from flask import Flask\n")                     # 정렬상 manifest(package.json)보다 앞
    _w(t, "vendor/package.json", json.dumps({"dependencies": {"express": "4"}}))
    _w(t, "vendor/LICENSE", "MIT")
    c = td.classify_product(str(t))
    assert c["kind"] == "cli" and c["scan"]["bundled"] == ["vendor"] and not any("서버·라우트" in e for e in c["evidence"])
    mono = tmp_path / "mono"
    _w(mono, "package.json", json.dumps({"workspaces": ["packages/*"]}))
    _w(mono, "packages/web/package.json", json.dumps({"dependencies": {"react": "18"}}))
    _w(mono, "packages/web/LICENSE", "MIT")
    c = td.classify_product(str(mono))
    assert c["kind"] == "web" and c["scan"]["product_modules"] == ["packages/web"] and c["scan"]["bundled"] == []
    cl = tmp_path / "cl"
    _w(cl, "pyproject.toml", "[project]\nname='c'\n[project.scripts]\nc='c:main'\n")
    for i in range(12):
        _w(cl, f"a{i:02d}.md", "#\n")
    _w(cl, "zz/server.py", "from fastapi import FastAPI\n")                       # 상한 뒤 웹 진입점
    _w(cl, ".claude/product-profile.json", json.dumps({"indicators": {"exclude": ["M01"]}}))
    monkeypatch.setattr(td, "WALK_LIMIT", 8)
    d = td.product_plan(str(cl))
    ind = {i["id"]: i for i in d["indicators"]}
    assert d["classification"]["scan"]["complete"] is False
    assert ind["M01"]["applies"] is False and "override" in ind["M01"]["reason"]   # 명시 제외 = N/A 유지
    assert all(i["applies"] in (True, None) for k, i in ind.items() if k != "M01")  # 근거 없는 비적용 확정 X
    assert d["denominator"]["undecided"] >= 1


def test_r375_83_bundled_excluded_from_all_counts_glob_exact_and_decl_issues(tmp_path):
    """83차 P1: 동봉 폴더의 html·코드·문서·스크립트도 판정 집계 제외(전체 통계는 별도) · workspace glob 정확 매칭(packages/*/web 은
    packages/x/web 만 · packages/x/tool 은 아님) · 선언 manifest 형식 오류 = 불확실 근거 + 미완전 + WBS 미판정 해소 단계 · LICENSE 단독 = 추정 표기."""
    t = tmp_path / "t"
    _w(t, "pyproject.toml", "[project]\nname='t'\n[project.scripts]\nt='t:main'\n")
    _w(t, "vendor/package.json", json.dumps({"name": "v"}))
    _w(t, "vendor/LICENSE", "MIT")
    _w(t, "vendor/index.html", "<html></html>")
    _w(t, "vendor/app.js", "console.log(1)\n")
    for i in range(6):
        _w(t, f"vendor/docs/d{i}.md", "#\n")
    c = td.classify_product(str(t))
    assert c["kind"] == "cli" and c["files"]["html"] == 0 and c["scan"]["bundled_files"] >= 9          # 동봉 html 이 정적 화면 근거 X
    assert any("추정" in e for e in c["evidence"]) and "추정" in c["scan"]["bundled_basis"]
    d = tmp_path / "d"
    for i in range(8):
        _w(d, f"g{i}.md", "#\n")
    _w(d, "vendor/package.json", json.dumps({"name": "v"}))
    _w(d, "vendor/LICENSE", "MIT")
    _w(d, "vendor/run.bat", "@echo off\n")
    assert td.classify_product(str(d))["kind"] == "docs"                                               # 동봉 스크립트 = CLI 근거 X
    g = tmp_path / "g"
    _w(g, "package.json", json.dumps({"workspaces": ["packages/*/web"]}))
    for sub in ("packages/a/web", "packages/a/tool"):
        _w(g, sub + "/package.json", json.dumps({"dependencies": {"react": "18"}} if sub.endswith("web") else {"bin": {"x": "x.js"}}))
        _w(g, sub + "/LICENSE", "MIT")
    c = td.classify_product(str(g))
    assert c["scan"]["product_modules"] == ["packages/a/web"] and c["scan"]["bundled"] == ["packages/a/tool"]
    bad = tmp_path / "bad"
    _w(bad, "package.json", "{깨짐")
    _w(bad, "x.py", "print(1)\n")
    dp = td.product_plan(str(bad))
    sc = dp["classification"]["scan"]
    assert sc["declared_issues"] and sc["complete"] is False
    assert any(w["id"] == "W9" and "하위 모듈 선언 확인 불가" in w["step"] for w in dp["wbs"])


# ── R375 합의 17: 분석 지문 공유 (변경 시만 다시 분석) ─────────────────────────────
import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(td, "CACHE_DIR", tmp_path_factory.mktemp("classify_cache"))   # 대상 스냅샷 범위 밖      # 실제 kit state 에 쓰지 않음
    monkeypatch.delenv("ORCH_TECH_CACHE", raising=False)


def test_r375_17_fingerprint_reuse_and_invalidation(tmp_path, monkeypatch):
    p = tmp_path / "proj"
    _w(p, "pyproject.toml", "[project]\nname='x'\n[project.scripts]\nx='x:main'\n")
    _w(p, "x.py", "def main():\n    pass\n")
    before = _snap(p)
    r1 = td.classify_product_cached(str(p))
    assert r1["cache"] == "miss" and r1["kind"] == "cli"
    calls = []
    real = td.classify_product
    monkeypatch.setattr(td, "classify_product", lambda pp: calls.append(pp) or real(pp))
    r2 = td.classify_product_cached(str(p))
    assert r2["cache"] == "hit" and r2["kind"] == "cli" and r2["fingerprint"] == r1["fingerprint"] and calls == []
    assert td.product_plan(str(p))["classification"]["cache"] == "hit"                   # 소비자(plan)도 공유
    assert _snap(p) == before                                                            # 대상에 쓰지 않음
    _w(p, "server.py", "from fastapi import FastAPI\napp = FastAPI()\n")                # 파일 추가 = 지문 변경
    r3 = td.classify_product_cached(str(p))
    assert r3["cache"] == "miss" and r3["fingerprint"] != r1["fingerprint"] and calls
    # override 내용 변경(파일 크기 같게) = 지문 변경
    _w(p, ".claude/product-profile.json", json.dumps({"kind": "web"}))
    r4 = td.classify_product_cached(str(p))
    _w(p, ".claude/product-profile.json", json.dumps({"kind": "cli"}))
    r5 = td.classify_product_cached(str(p))
    assert r4["kind"] == "web" and r5["kind"] == "cli" and r5["cache"] == "miss"
    # 깨진 캐시 = 다시 분석 (예외 X) · 끄기
    for f in td.CACHE_DIR.glob("*.json"):
        f.write_text("{깨짐", encoding="utf-8")
    assert td.classify_product_cached(str(p))["cache"] == "miss"
    monkeypatch.setenv("ORCH_TECH_CACHE", "0")
    assert td.classify_product_cached(str(p))["cache"] == "off"
    assert not list(td.CACHE_DIR.glob("*.tmp")) and not list(td.CACHE_DIR.glob(".*.tmp"))


def test_r375_17_incomplete_scan_not_cached(tmp_path, monkeypatch):
    p = tmp_path / "big"
    for i in range(6):
        _w(p, f"m{i}.md", "# 문서\n")
    monkeypatch.setattr(td, "WALK_LIMIT", 3)                                             # 상한 도달 = 불완전
    r1 = td.classify_product_cached(str(p))
    assert r1["scan"]["truncated"] and r1["cache"] == "miss"
    assert td.classify_product_cached(str(p))["cache"] == "miss"                        # 불완전 판정은 굳히지 않음
    assert not list(td.CACHE_DIR.glob("*.json"))


def test_r375_0047_cache_hidden_input_same_size_mtime_mid_change_corrupt_and_big_manifest(tmp_path, monkeypatch):
    """00470769: 숨김 입력(.claude 존재) 생성·삭제 = 재분석 · 크기·시각이 같은 내용 변경도 실제로 읽은 입력 해시로 잡음 ·
    분석 도중 변경 = 저장 X · 필수 필드 빠진 유효 JSON = 재분석 · 큰 manifest 도 상한 읽기."""
    p = tmp_path / "proj"
    _w(p, "pyproject.toml", "[project]\nname='x'\n[project.scripts]\nx='x:main'\n")
    _w(p, "x.py", "def main():\n    pass\n")
    r1 = td.classify_product_cached(str(p))
    assert r1["cache"] == "miss" and r1["ai_workflow"] is False
    (p / ".claude").mkdir()
    r2 = td.classify_product_cached(str(p))
    assert r2["cache"] == "miss" and r2["ai_workflow"] is True                           # 숨김 입력 생성 = 재분석
    (p / ".claude").rmdir()
    assert td.classify_product_cached(str(p))["ai_workflow"] is False
    assert td.classify_product_cached(str(p))["cache"] == "hit"
    f = p / "x.py"
    st = f.stat()
    f.write_bytes(b"from fastapi import FastAPI\n".ljust(st.st_size, b" ")[: st.st_size])  # 같은 바이트 크기
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))                                     # 같은 수정 시각
    assert f.stat().st_size == st.st_size and f.stat().st_mtime_ns == st.st_mtime_ns
    r3 = td.classify_product_cached(str(p))
    assert r3["cache"] == "miss"                                                         # 읽은 입력 해시로 변경 감지
    # 분석 도중 변경 = 저장 X
    real = td.classify_product

    def mutate(pp):
        out = real(pp)
        _w(p, "late.py", "print(1)\n")
        return out
    monkeypatch.setattr(td, "classify_product", mutate)
    for c in td.CACHE_DIR.glob("*.json"):
        c.unlink()
    r4 = td.classify_product_cached(str(p))
    assert r4["cache"] == "miss" and "분석 중 입력 변경" in r4.get("cache_note", "") and not list(td.CACHE_DIR.glob("*.json"))
    monkeypatch.setattr(td, "classify_product", real)
    td.classify_product_cached(str(p))
    cf = next(td.CACHE_DIR.glob("*.json"))
    d = json.loads(cf.read_text(encoding="utf-8"))
    d["result"].pop("scan")
    cf.write_text(json.dumps(d), encoding="utf-8")                                       # 유효 JSON · 필수 필드 빠짐
    assert td.classify_product_cached(str(p))["cache"] == "miss"
    _w(p, "package.json", json.dumps({"name": "big", "description": "x" * 3_000_000}))  # 3MB manifest
    r5 = td.classify_product_cached(str(p))
    assert r5["ok"] and r5["cache"] == "miss" and not list(td.CACHE_DIR.glob("*.tmp")) and not list(td.CACHE_DIR.glob(".*.tmp"))


def test_r375_def4400d_threads_isolated_and_tampered_reads_rejected(tmp_path):
    """def4400d: 읽기 기록이 스레드별(동시 두 프로젝트 섞임 X) · 캐시의 reads 경로가 프로젝트 밖·상한 이상·형식 오류면 재분석."""
    import threading
    ps = []
    for nm in ("a", "b"):
        p = tmp_path / nm
        _w(p, "pyproject.toml", "[project]\nname='%s'\n[project.scripts]\nx='x:main'\n" % nm)
        for i in range(30):
            _w(p, f"m{i}.py", "def f():\n    return %d\n" % i)
        ps.append(p)
    out = {}

    def run(p):
        out[p.name] = td.classify_product_cached(str(p))
    th = [threading.Thread(target=run, args=(p,)) for p in ps]
    [t.start() for t in th]
    [t.join() for t in th]
    for cf in td.CACHE_DIR.glob("*.json"):
        d = json.loads(cf.read_text(encoding="utf-8"))
        root = str(Path(d["path"]).resolve())
        assert d["reads"] and all(str(Path(x[0]).resolve()).startswith(root) for x in d["reads"])   # 섞임 X
    p = ps[0]
    assert td.classify_product_cached(str(p))["cache"] == "hit"
    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    for bad in ([], [[str(outside), 10, "x"]], [[str(p / "m0.py"), 10 ** 9, "x"]], [["a", "b"]], "not-a-list"):
        cf = next(c for c in td.CACHE_DIR.glob("*.json") if json.loads(c.read_text(encoding="utf-8"))["path"] == str(p.resolve()))
        d = json.loads(cf.read_text(encoding="utf-8"))
        d["reads"] = bad
        if not bad:                                              # 0ba3b013: 읽은 입력 0 + 파일 목록까지 손상돼 «코드 없음» 으로 보이는 캐시
            d["result"]["files"], d["result"]["manifests"] = {}, []
        cf.write_text(json.dumps(d), encoding="utf-8")
        assert td.classify_product_cached(str(p))["cache"] == "miss", bad
