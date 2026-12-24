"""R375 0489578f (12-23 독립 판정 9f12eb40 잔여 «실제 설치 플러그인/기준선 변경 전체 지문»).

반례: 격리 게이트 env_key 는 설치 패키지 전체(name==version)를 지문에 넣는데
검증기 _env_fp_calc 는 pytest 플러그인(pytest11)만 넣어 — 시험이 쓰는 일반 패키지(psutil 등) 판이 바뀌어도
같은 지문 = 이전 통과를 재사용할 수 있었다. 두 지문이 같은 입력에 같이 반응해야 한다.
역검증: IV_SRC=<수정 전 판> 이면 일반 패키지 판 변경 시험이 실패해야 한다.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from importlib import metadata as md
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("iv_0489pkg", SRC)
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)


class _Dist:
    def __init__(self, name, v):
        self.metadata = {"Name": name}
        self.version = v


class _EP:
    def __init__(self, name, v):
        self.name, self.dist = name, _Dist(name, v)


class _EPS(list):
    def select(self, group):
        return self if group == "pytest11" else []


def _fp(monkeypatch, tmp_path, dists):
    monkeypatch.setattr(md, "entry_points", lambda: _EPS([_EP("xdist", "3.8.0")]))   # 플러그인 목록은 고정
    monkeypatch.setattr(md, "distributions", lambda: list(dists))
    return iv._env_fp_calc(tmp_path, True)


def test_non_plugin_package_version_change_changes_fingerprint(tmp_path, monkeypatch):
    a = _fp(monkeypatch, tmp_path, [_Dist("psutil", "7.2.2"), _Dist("pytest", "9.0.0")])
    b = _fp(monkeypatch, tmp_path, [_Dist("psutil", "7.3.0"), _Dist("pytest", "9.0.0")])
    assert a and b and a != b


def test_same_packages_same_fingerprint_any_order(tmp_path, monkeypatch):
    a = _fp(monkeypatch, tmp_path, [_Dist("psutil", "7.2.2"), _Dist("pytest", "9.0.0")])
    b = _fp(monkeypatch, tmp_path, [_Dist("pytest", "9.0.0"), _Dist("psutil", "7.2.2")])
    assert a and a == b


def test_package_list_unreadable_means_no_reuse(tmp_path, monkeypatch):
    monkeypatch.setattr(md, "entry_points", lambda: _EPS([]))

    def boom():
        raise RuntimeError("distributions unreadable")
    monkeypatch.setattr(md, "distributions", boom)
    assert iv._env_fp_calc(tmp_path, True) == ""          # 지문 불명 = 재사용 안 함 (플러그인 목록 실패와 같은 계약)
