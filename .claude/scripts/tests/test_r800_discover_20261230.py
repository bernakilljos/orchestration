"""R800 — design-gate.py discover: 폴더 내용만으로 화면 종류를 판별한다 (이름·경로·포트 고정 없음)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

DG = Path(os.environ.get("R800_DESIGN_GATE") or Path(__file__).resolve().parents[1] / "design-gate.py")


def _run(folder):
    p = subprocess.run([sys.executable, "-X", "utf8", str(DG), "discover", str(folder)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    return p.returncode, json.loads(p.stdout)


def _make(root, files):
    for name, body in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(body, encoding="utf-16" if name.startswith("u16") else "utf-8")
    return root


@pytest.mark.parametrize("files,kinds", [
    ({"a/package.json": '{"dependencies":{"react-dom":"1"},"scripts":{"dev":"x"}}'}, {"web"}),
    ({"Views/Home.cshtml": "<p>"}, {"web"}),
    ({"srv.py": "from http.server import HTTPServer\nP='<!doctype html>'\n"}, {"web"}),
    ({"package.json": '{"dependencies":{"react-native":"1"}}'}, {"mobile"}),
    ({"pubspec.yaml": "dependencies:\n  flutter:\n    sdk: flutter\n"}, {"mobile"}),
    ({"x.csproj": "<UseWindowsForms>true</UseWindowsForms>"}, {"pc"}),
    ({"g.py": "import tkinter as tk\n"}, {"pc"}),
    ({"r.pptx": "x"}, {"document"}),
    ({"g.py": "import tkinter\n", "w/index.html": "<html>", "m.py": "from docx import Document\nd=Document()\nd.save(1)\n"}, {"pc", "web", "document"}),
    ({"old.csproj": '<OutputType>WinExe</OutputType>'}, {"pc"}),                         # 구형 .NET WinForms
    ({"u16.csproj": "<UseWPF>true</UseWPF>"}, {"pc"}),
    ({"Directory.Build.props": "<UseWPF>true</UseWPF>", "a/a.csproj": "<Project/>"}, {"pc"}),
    ({"m.csproj": "<UseMaui>true</UseMaui>"}, {"pc", "mobile"}),
    ({"index.php": "<?php echo 1; ?><div>a</div>"}, {"web"}),
    ({"A.java": "import javax.swing.JFrame;\n"}, {"pc"}),
    ({"s.js": "app.get('/',(q,res)=>res.sendFile('a.html'))"}, {"web"}),
    ({"a.js": "x=1", "a.css": "b{}"}, {"web"}),
    ({"a.py": "from fastapi.responses import HTMLResponse\nx=HTMLResponse('<h1>')\n"}, {"web"}),
    ({"package.json": '{"dependencies":{"react-native":"1"}}', "src/App.tsx": "x"}, {"mobile"}),
    ({"a.py": "from flask import Flask\ndef i(): return '<h1>Hi</h1>'\n"}, {"web"}),
    ({"App.xaml": "<ContentPage xmlns='http://xamarin.com/schemas/2014/forms'/>"}, {"mobile"}),
])
def test_finds_each_kind(tmp_path, files, kinds):
    rc, r = _run(_make(tmp_path, files))
    assert (rc, r["status"], set(r["surfaces"])) == (0, "FOUND", kinds)


@pytest.mark.parametrize("files", [
    {"web/frontend/job.py": "print(1)\n", "README.md": "x", "Dockerfile": "FROM a", "requirements.txt": "x", ".gitignore": "x", "c.yml": "a: 1", "q.sql": "select 1", "r.sh": "ls"},                                   # 폴더 이름만 화면 같음
    {"api.py": "from fastapi import FastAPI\napp=FastAPI()\n"},               # 화면 없는 서버
    {"job.py": "import os, json\nimport requests\nfrom core.db import x\nfrom . import y\n", "core/db.py": "import sqlite3\n", "s.js": "require('fs');require('./a')",
     "A.cs": "using System.Text;\nusing My.Data;\nnamespace My.Api {}\n", "B.cs": "namespace My.Data;\n", "C.java": "package a.b;\nimport java.util.List;\nimport a.b.D;\n"},   # 아는 부품과 자기 코드뿐
    {"job.py": "print(1)\n", "logs/r.xlsx": "x", "a.pdf": "x"},                # 자료로 놓인 문서
    {"job.py": "print(1)\n", "node_modules/x/package.json": '{"dependencies":{"vue":"1"}}', ".claude/a.html": "<html>",
     "plugins/exec_orch/p.md": "x", "plugins/v/check.html": "<html>"},   # 남의 파일·전파된 키트
    {"lib/core.py": "import os\n", "lib/py.typed": ""},      # 12-31 타입 표식(PEP 561)은 화면 단서가 아니다
    {"cli.py": "import click\n", "setup.py": "from setuptools import setup\n", "MANIFEST.in": "x", "LICENSE-MIT": "x", "MAINTAINERS": "x", "CITATION.cff": "x",
     ".mailmap": "x", ".git-blame-ignore-revs": "x", ".npmrc": "x"},      # 01-01 저장소 관리 파일과 설치용 부품
])
def test_no_screen_is_skip(tmp_path, files):
    rc, r = _run(_make(tmp_path, files))
    assert (rc, r["status"], r["surfaces"]) == (0, "SKIP", {})


@pytest.mark.parametrize("files", [{}, {"readme.md": "x"}, {"main.go": "package main"}, {"App.swift": "import UIKit"}, {"job.py": "x=1\n", "package.json": "{깨짐"}, {"job.py": "x=1\n", "package.json": "[]"},
                                   {"doc.py": "# import tkinter 를 쓰지 않는다\nX='<html>'\n"},                       # 단서만 있음
                                   {"gen.js": "const d=require('docx')"}, {"p.cs": "using OfficeOpenXml;\n"}, {"A.java": "import org.apache.poi.xwpf.usermodel.XWPFDocument;\n"},
                                   {"S.java": 'out.println("<html><body>x</body></html>");'}, {"P.cs": 'Results.Content("x","text/html");'},
                                   {"g.py": "import pygame\n"}, {"g.py": "import webview\n"}, {"a.py": "x=1\n", "Ui.scala": "x"},
                                   {"a.py": "from docx import Document\nprint(Document('in.docx').paragraphs)\n"},   # 읽기만 함
                                   {"s.js": "app.get('/f',(q,r)=>r.sendFile('/d/a.zip'))", "a.py": "# pdf\n"},
                                   {"a.py": "# pad\n" * 60000 + "import tkinter\n"},                                # 앞부분만 읽힘
                                   {"job.py": "x=1\n", "tests/fixtures/sample.html": "<html></html>"},              # 시험 자료
                                   {"job.py": "x=1\n", "package.json": "[" * 100000},
                                   {"g.py": "import turtle\n"}, {"g.py": "import os, cv2 as c\nc.imshow('a', 1)\n"}, {"g.py": "import plotly.express as px\npx.bar().show()\n"},
                                   {"g.py": "from PIL import ImageTk\n"}, {"g.py": "import urwid\n"}, {"g.bat": "mshta a\n"},
                                   {"g.js": "import x from 'blessed'\n"}, {"G.cs": "using Terminal.Gui;\n"}, {"G.java": "import com.googlecode.lanterna.Screen;\n"}, {"g.php": "<?php\nuse Gui\\Win;\n"},
                                   {"a.ps1": "Get-Process | Out-GridView\n"}, {"a.sh": "osascript -e 'display dialog 1'\n"},
                                   {"Terminal/x.py": "y=1\n", "G.cs": "using Terminal.Gui;\n"},                    # 파이썬 폴더 이름이 C# 부품을 가리지 않는다
                                   {"a.py": "import aiohttp\ndef f(): return f'<b>1</b>'\n"},                      # 웹 요청만 하는 쪽
                                   {"a.py": "from docx import Document\nfrom PIL import Image\nd=Document('a.docx')\nimg=Image.new('L',(1,1))\nimg.save('a.png')\n"}])
def test_unsure_is_unknown_not_skip(tmp_path, files):
    rc, r = _run(_make(tmp_path, files))
    assert (rc, r["status"]) == (3, "UNKNOWN")


@pytest.mark.parametrize("name,body", [("Main.storyboard", "<document/>"), ("res/layout/a.xml", "<LinearLayout/>"), ("a.mm", "x"), ("a.ui", "<ui/>"), ("a.dfm", "object"), ("w.srw", "x"),
                                       ("a.hbs", "{{x}}"), ("a.twig", "x"), ("a.pug", "div"), ("a.asp", "<%"), ("a.html", "<nav>x</nav>"), ("w.h", "CreateWindow"),
                                       ("dist/a.html", "<html>"), ("cap.ps1", "Add-Type -AssemblyName System.Windows.Forms\n[System.Windows.Forms.Screen]::PrimaryScreen"), ("x.처음보는것", "x")])
def test_any_file_we_do_not_know_prevents_skip(tmp_path, name, body):
    rc, r = _run(_make(tmp_path, {"job.py": "x=1\n", name: body}))
    assert (rc, r["status"], r["surfaces"]) == (3, "UNKNOWN", {})


def test_powershell_window_is_pc(tmp_path):
    assert _run(_make(tmp_path, {"w.ps1": "$f = New-Object System.Windows.Forms.Form\n"}))[1]["surfaces"] == {"pc": ["w.ps1"]}


def test_missing_folder_is_unknown(tmp_path):
    rc, r = _run(tmp_path / "none")
    assert (rc, r["status"]) == (3, "UNKNOWN")


def test_run_method_and_address_come_from_the_project(tmp_path):
    _make(tmp_path, {"ui/package.json": '{"dependencies":{"vue":"1"},"scripts":{"serve":"x","electron:serve":"z","lint":"y"}}',
                     "Properties/launchSettings.json": '{"profiles":{"a":{"applicationUrl":"https://localhost:7123;http://localhost:5123"}}}'})
    _, r = _run(tmp_path)
    assert (r["run"], r["urls"]) == (["ui/package.json: npm run serve", "ui/package.json: npm run electron:serve"], ["http://localhost:5123", "https://localhost:7123"])


def test_run_method_for_dotnet_and_python_web(tmp_path):
    _make(tmp_path, {"w/w.csproj": '<Project Sdk="Microsoft.NET.Sdk.Web"/>', "w/V.cshtml": '<meta name="viewport" content="width=device-width">',
                     "a.py": "from flask import Flask\ndef i(): return '<h1>Hi</h1>'\nif __name__ == '__main__': pass\n"})
    _, r = _run(tmp_path)
    assert (r["run"], r["viewport"]) == (["a.py: python a.py", "w/w.csproj: dotnet run --project w/w.csproj"], "responsive")


@pytest.mark.parametrize("extra", [{"Main.storyboard": "<document/>"}, {"main.go": "package main"}, {"build/gui.py": "x=1"}, {"g.py": "import turtle\n"}])
def test_found_surface_does_not_hide_an_unknown_one(tmp_path, extra):
    _, r = _run(_make(tmp_path, {"w/index.html": "<html>", **extra}))
    assert (r["status"], r["other_surfaces"]) == ("FOUND", "UNKNOWN")


@pytest.mark.parametrize("name,body", [("ps1", "ls | Out-GridView"), ("sh", "zenity --info"), ("java", 'class A { String s = "<html><body>x</body></html>"; }')])
def test_order_of_file_names_does_not_change_the_answer(tmp_path, name, body):
    got = [_run(_make(tmp_path / str(i), {f"{a}.html": "<html>", f"{b}.{name}": body}))[1]["other_surfaces"] for i, (a, b) in enumerate((("a", "z"), ("z", "a")))]
    assert got == ["UNKNOWN", "UNKNOWN"]


@pytest.mark.parametrize("name", ["a.pptx", "a.pdf", "a.xlsx"])
def test_document_without_a_tool_is_blocked(tmp_path, name):
    assert _run(_make(tmp_path, {name: "x"}))[1]["capture"] == {"document": "BLOCKED"}


def test_style_sheet_width_rule_is_responsive(tmp_path):
    assert _run(_make(tmp_path, {"index.html": "<html>", "a.css": "@media (max-width: 600px) { a{} }"}))[1]["viewport"] == "responsive"


def test_only_known_files_means_no_other_surface(tmp_path):
    assert _run(_make(tmp_path, {"w/index.html": "<html>", "a.py": "import os\n"}))[1]["other_surfaces"] == "NONE"


def test_addresses_written_in_the_code(tmp_path):
    _make(tmp_path, {"a.py": "from flask import Flask\ndef i(): return '<h1>Hi</h1>'\napp.run(port=5055)\n", "ui/vite.config.ts": "export default {server:{port: 4321}}", "s.js": "app.listen(3001)",
                     "g.py": "import tkinter\nif __name__ == '__main__': pass\n"})
    _, r = _run(tmp_path)
    assert (r["urls"], r["run"]) == (["http://localhost:3001", "http://localhost:4321", "http://localhost:5055"], ["g.py: python g.py"])


def test_javafx_style_sheet_is_not_web(tmp_path):
    assert set(_run(_make(tmp_path, {"A.java": "import javafx.application.Application;\n", "a.css": ".x{}"}))[1]["surfaces"]) == {"pc"}


def test_reads_only(tmp_path):
    _make(tmp_path, {"index.html": "<html>"})
    _run(tmp_path)
    assert [p.name for p in tmp_path.rglob("*")] == ["index.html"]


def test_linked_folder_outside_is_not_this_solution(tmp_path):
    out = _make(tmp_path / "out", {"index.html": "<html>"})
    sol = _make(tmp_path / "sol", {"job.py": "x=1\n"})
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(out), str(sol / "link"))
    else:
        (sol / "link").symlink_to(out)
    assert _run(sol)[1]["status"] == "SKIP"


def test_surface_without_a_capture_tool_is_blocked(tmp_path):
    _, r = _run(_make(tmp_path, {"AndroidManifest.xml": "x"}))
    assert r["capture"] == {"mobile": "BLOCKED"}


@pytest.mark.parametrize("files,run", [
    ({"a.csproj": '<Project Sdk="Microsoft.NET.Sdk"><UseWindowsForms>true</UseWindowsForms></Project>'}, ["a.csproj: dotnet run --project a.csproj"]),
    ({"pubspec.yaml": "dependencies:\n  flutter:\n    sdk: flutter\n"}, ["pubspec.yaml: flutter run"]),
])
def test_how_to_run_desktop_and_flutter(tmp_path, files, run):
    _, r = _run(_make(tmp_path, files))
    assert (r["run"], r["run_status"]) == (run, "FOUND")


@pytest.mark.parametrize("files,status", [
    ({"a.csproj": "<Project ToolsVersion='4.0'><OutputType>WinExe</OutputType></Project>"}, "UNKNOWN"),
    ({"index.html": "<html>"}, "UNKNOWN"),
    ({"a.py": "import os\n"}, "NONE"),
])
def test_how_to_run_not_found_is_said(tmp_path, files, status):
    _, r = _run(_make(tmp_path, files))
    assert (r["run"], r["run_status"]) == ([], status)


@pytest.mark.parametrize("name,body,size", [
    ("playwright.config.ts", "export default {use:{viewport: { width: 390, height: 844 }}}", ["390x844"]),
    ("main.js", "const {BrowserWindow}=require('electron'); new BrowserWindow({ show: false, width: 1200, height: 800 })", ["1200x800"]),
    ("F.Designer.cs", "this.ClientSize = new System.Drawing.Size(800, 450);", ["800x450"]),
    ("g.py", "import tkinter\ntkinter.Tk().geometry('640x480')\n", ["640x480"]),
    ("chart.js", "draw({ width: 300, height: 200 })", []),
])
def test_screen_size_written_in_the_code(tmp_path, name, body, size):
    _, r = _run(_make(tmp_path, {name: body}))
    assert (r["viewport_sizes"], r["viewport"]) == (size, "DECLARED" if size else "UNKNOWN")


@pytest.mark.parametrize("extra,status", [({"w/index.html": "<html>"}, "UNKNOWN"), ({}, "FOUND")])
def test_document_builder_is_not_a_way_to_open_the_screen(tmp_path, extra, status):
    _, r = _run(_make(tmp_path, {"d.py": "import reportlab\nif __name__ == '__main__': pass\n", **extra}))
    assert (r["run"], r["run_status"]) == (["d.py: python d.py"], status)


@pytest.mark.parametrize("name,body,found", [
    ("run.bat", "rem java -jar x\n\"%JAVA%\" -Dx=1 -jar \"%JAR%\"\n", True), ("run.ps1", "& $java -jar $jar\n", True), ("go.sh", "exec uvicorn app:app\n", True), ("go.cmd", "npm run dev\n", True),
    ("build.bat", "mvn -B package\nnpm run build\n", False), ("note.bat", "rem java -jar x\necho java -jar x\n", False), ("tests/run.sh", "npm start\n", False),
])
def test_script_that_starts_the_server(tmp_path, name, body, found):
    _, r = _run(_make(tmp_path, {"index.html": "<html>", name: body}))
    assert (r["run"], r["run_status"]) == (([f"{name}: {name}"], "FOUND") if found else ([], "UNKNOWN"))


@pytest.mark.parametrize("name,body", [("application.yml", "server:\n  servlet:\n    x: 1\n  port: ${A_PORT:8091}\n"), ("application-dev.properties", "server.port=8091\n")])
def test_spring_port(tmp_path, name, body):
    assert _run(_make(tmp_path, {"index.html": "<html>", name: body}))[1]["urls"] == ["http://localhost:8091"]


def test_import_inside_a_text_block_is_not_a_window(tmp_path):
    _, r = _run(_make(tmp_path, {"a.py": 'T = """\nimport tkinter\n"""\n'}))
    assert (r["status"], r["surfaces"]) == ("UNKNOWN", {})


@pytest.mark.parametrize("dep,status", [("blessed", "UNKNOWN"), ("express", "SKIP")])
def test_package_not_called_in_code_is_a_hint(tmp_path, dep, status):
    assert _run(_make(tmp_path, {"a.js": "let x = 1\n", "package.json": '{"dependencies":{"%s":"1"}}' % dep}))[1]["status"] == status


def test_system_message_box_is_a_hint(tmp_path):
    assert _run(_make(tmp_path, {"a.py": "import ctypes\nctypes.windll.user32.MessageBoxW(0, 'x', 'y', 0)\n"}))[1]["status"] == "UNKNOWN"


@pytest.mark.parametrize("name", ["a.py", "a.java", "a.cs", "a.vb", "a.php", "a.bat"])
def test_many_blank_lines_do_not_slow_it_down(tmp_path, name):
    t0 = time.monotonic()
    _run(_make(tmp_path, {name: "\n" * 20000 + "x\n"}))
    assert time.monotonic() - t0 < 10


# ── 12-30 4단계 VLM: 판별 결과를 기존 캡처 기록으로 잇는다 (discover-record) — 실제 캡처 없음 · 시험 PNG 는 직접 만든 이미지 ──

@pytest.fixture
def dg(tmp_path, monkeypatch):
    import importlib.util
    from PIL import Image
    monkeypatch.setenv("DESIGN_REVIEW_ROOT", str(tmp_path / "rec"))
    monkeypatch.setenv("DESIGN_REVIEW_PNG_ROOT", str(tmp_path / "png"))
    spec = importlib.util.spec_from_file_location("dg_r800_link", str(DG))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "_capture_tool", lambda kind, docx=False: "tool-x")
    png = tmp_path / "shot.png"
    im = Image.new("RGB", (32, 24), (10, 20, 30))
    im.putpixel((3, 3), (200, 0, 0))
    im.save(png)
    return m, png


def _captures(tmp_path):
    f = tmp_path / "rec" / "p" / "captures.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []


WEB = {"index.html": "<html>"}


def test_found_surface_of_a_listed_screen_is_recorded_with_what_was_found(tmp_path, dg):
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="index.html")["id"]
    r = m.record_discovered_capture("p", str(_make(tmp_path / "src", WEB)), sid, str(png), "web", "abc1234")
    assert r["recorded"] is True and r["discover"]["status"] == "FOUND"
    (rec,) = _captures(tmp_path)
    assert rec["discover"] == {"surface": "web", "status": "FOUND", "other_surfaces": "NONE", "capture": "tool-x",
                               "viewport": "UNKNOWN", "run_status": "UNKNOWN", "screen_file": "index.html", "viewport_source": "png_size"}


@pytest.mark.parametrize("files,surface,tool,why", [
    ({"note.xyz": "x"}, "web", "tool-x", "UNKNOWN"),                      # 판별 불가
    ({"job.py": "x=1\n"}, "web", "tool-x", "SKIP"),                       # 화면 없음
    (WEB, "pc", "tool-x", "NOT_FOUND"),                                   # 판별에 없는 종류를 찍었다고 함
    (WEB, "web", "BLOCKED", "BLOCKED"),                                   # 찍을 기존 도구 없음
])
def test_anything_short_of_a_found_capturable_surface_records_nothing(tmp_path, dg, monkeypatch, files, surface, tool, why):
    m, png = dg
    monkeypatch.setattr(m, "_capture_tool", lambda kind, docx=False: tool)
    sid = m.add_screen("p", "route", "/home", file="index.html")["id"]
    r = m.record_discovered_capture("p", str(_make(tmp_path / "src", files)), sid, str(png), surface, "abc1234")
    assert r["recorded"] is False and r["stopped"] == why
    assert _captures(tmp_path) == []


def test_screen_that_cannot_be_tied_to_the_folder_is_not_recorded(tmp_path, dg):
    """화면 목록에 파일 정보가 없으면 그 화면이 이 폴더의 것인지 대조할 수 없다 — 관계없는 폴더로 판별해도 기록되던 것."""
    m, png = dg
    sid = m.add_screen("p", "route", "/home")["id"]
    other = _make(tmp_path / "pc", {"main.py": "import tkinter\nroot=tkinter.Tk()\n"})
    r = m.record_discovered_capture("p", str(other), sid, str(png), "pc", "abc1234")
    assert r["recorded"] is False and r["stopped"] == "UNKNOWN" and r["discover"]["status"] == "FOUND"
    assert _captures(tmp_path) == []


@pytest.mark.parametrize("file", ["src/Home.vue", "../outside.html"])
def test_screen_whose_file_is_not_in_the_folder_is_not_recorded(tmp_path, dg, file):
    m, png = dg
    (tmp_path / "outside.html").write_text("<html>", encoding="utf-8")
    sid = m.add_screen("p", "route", "/home", file=file)["id"]
    r = m.record_discovered_capture("p", str(_make(tmp_path / "src", WEB)), sid, str(png), "web", "abc1234")
    assert r["recorded"] is False and r["stopped"] == "MISMATCH"
    assert _captures(tmp_path) == []


@pytest.mark.parametrize("body", [b"", b"not a png", b"\x89PNG\r\n\x1a\nxx"])
def test_file_that_is_not_an_image_is_refused(tmp_path, dg, body):
    m, _png = dg
    bad = tmp_path / "bad.png"
    bad.write_bytes(body)
    sid = m.add_screen("p", "route", "/home", file="index.html")["id"]
    with pytest.raises(ValueError):
        m.record_capture("p", sid, str(bad), "abc1234")
    with pytest.raises(ValueError):
        m.record_discovered_capture("p", str(_make(tmp_path / "src", WEB)), sid, str(bad), "web", "abc1234")
    assert _captures(tmp_path) == []


def test_size_not_given_is_taken_from_the_image_not_assumed(tmp_path, dg):
    """크기를 주지 않으면 모바일 화면도 1440x900 으로 적히던 것 → 실제 이미지 크기."""
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="pubspec.yaml")["id"]
    mob = _make(tmp_path / "mob", {"pubspec.yaml": "name: a\ndependencies:\n  flutter:\n    sdk: flutter\n"})
    m.record_discovered_capture("p", str(mob), sid, str(png), "mobile", "abc1234")
    m.record_discovered_capture("p", str(mob), sid, str(png), "mobile", "abc1235", viewport="390x844")
    got = [(r["viewport"], r["discover"]["viewport_source"]) for r in _captures(tmp_path)]
    assert got == [("32x24", "png_size"), ("390x844", "given")]


def test_screen_not_on_the_list_is_refused(tmp_path, dg):
    m, png = dg
    with pytest.raises(ValueError):
        m.record_discovered_capture("p", str(_make(tmp_path / "src", WEB)), "p:route:home", str(png), "web", "abc1234")
    assert _captures(tmp_path) == []


def test_discover_record_command_stops_with_code_3(tmp_path):
    env = {**os.environ, "DESIGN_REVIEW_ROOT": str(tmp_path / "rec"), "DESIGN_REVIEW_PNG_ROOT": str(tmp_path / "png")}
    from PIL import Image
    png = tmp_path / "shot.png"
    Image.new("RGB", (32, 24), (1, 2, 3)).save(png)
    src = _make(tmp_path / "src", {"job.py": "x=1\n"})
    p = subprocess.run([sys.executable, "-X", "utf8", str(DG), "screens-add", "p", "--kind", "route", "--path", "/home", "--file", "job.py"],
                       capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)
    assert p.returncode == 0
    p = subprocess.run([sys.executable, "-X", "utf8", str(DG), "discover-record", "p", str(src), "p:route:home", str(png),
                        "--surface", "web", "--sha", "abc1234"], capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)
    assert p.returncode == 3 and json.loads(p.stdout)["stopped"] == "SKIP" and not (tmp_path / "rec" / "p" / "captures.jsonl").exists()


def test_record_after_a_torn_line_is_not_lost(tmp_path, dg):
    """기록하다 끊긴 반쪽 줄 뒤에 붙여 쓰면 새 기록까지 읽히지 않았다."""
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.txt")["id"]
    m.record_capture("p", sid, str(png), "abc1234")
    cap = next(tmp_path.rglob("captures.jsonl"))
    with open(cap, "ab") as f:
        f.write(b'{"ts": "2026')
    m.record_capture("p", sid, str(png), "abc1235")
    assert [r["commit_sha"] for r in m._jsonl(cap)] == ["abc1234", "abc1235"]


@pytest.mark.parametrize("cut", ["머리만", "뒤가 잘림", "가운데 깨짐"])
def test_broken_png_is_not_recorded(tmp_path, dg, cut):
    """머리 24바이트만 맞으면 캡처로 기록되던 것 — 쓰다 끊긴 그림은 판독할 수 없다."""
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="index.html")["id"]
    b = png.read_bytes()
    mid = b.index(b"IDAT") + 6
    png.write_bytes({"머리만": b[:24], "뒤가 잘림": b[:-14], "가운데 깨짐": b[:mid] + bytes([b[mid] ^ 255]) + b[mid + 1:]}[cut])
    with pytest.raises(ValueError):
        m.record_capture("p", sid, str(png), "abc1234")
    assert _captures(tmp_path) == []


@pytest.mark.parametrize("name,body", [("README.md", "# 설명\n"), ("g.py", "import tkinter\n"), ("notes.txt", "x\n")])
def test_file_that_is_not_that_kind_of_screen_is_a_mismatch(tmp_path, dg, name, body):
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file=name)["id"]
    r = m.record_discovered_capture("p", str(_make(tmp_path / "src", {**WEB, name: body})), sid, str(png), "web", "abc1234")
    assert (r["recorded"], r["stopped"]) == (False, "MISMATCH") and _captures(tmp_path) == []


def test_component_file_without_its_own_evidence_is_still_accepted(tmp_path, dg):
    """화면 파일만 봐서는 종류를 모르는 소스(부품 파일)는 폴더의 판별을 따른다 — 막지 않는다."""
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="home.ts")["id"]
    r = m.record_discovered_capture("p", str(_make(tmp_path / "src", {**WEB, "home.ts": "export const a = 1\n"})), sid, str(png), "web", "abc1234")
    assert r["recorded"] is True


@pytest.mark.parametrize("files,screen,surface", [
    ({"package.json": '{"dependencies":{"react-native":"1"}}', "src/App.tsx": "export default 1\n"}, "src/App.tsx", "mobile"),
    ({"package.json": '{"dependencies":{"electron":"1"}}', "index.html": "<html><body><div>a</div></body></html>"}, "index.html", "pc"),
])
def test_web_technology_inside_an_app_is_accepted(tmp_path, dg, files, screen, surface):
    """화면 파일만 떼어 보면 «웹» 이라 앱·PC 화면을 거부하던 것 — 앱이 웹 기술로 화면을 그리는 것은 정상이다."""
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file=screen)["id"]
    r = m.record_discovered_capture("p", str(_make(tmp_path / "src", files)), sid, str(png), surface, "abc1234")
    assert r["recorded"] is True, r


def test_failed_copy_leaves_no_temporary_file(tmp_path, dg, monkeypatch):
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    monkeypatch.setattr(m.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("locked")))
    with pytest.raises(OSError):
        m.record_capture("p", sid, str(png), "abc1234")
    assert _captures(tmp_path) == [] and not list((tmp_path / "png").rglob("*.tmp"))


def test_blank_screen_is_not_recorded_as_a_capture(tmp_path, dg):
    """한 가지 색뿐인 그림 = 아직 그려지지 않은 화면 — 판독할 것이 없다 (R800 «빈 이미지» 반례)."""
    from PIL import Image
    m, _png = dg
    white = tmp_path / "white.png"
    Image.new("RGB", (32, 24), (255, 255, 255)).save(white)
    sid = m.add_screen("p", "route", "/home", file="index.html")["id"]
    src = _make(tmp_path / "src", {"index.html": "<html><body><div>a</div></body></html>"})
    r = m.record_discovered_capture("p", str(src), sid, str(white), "web", "abc1234")
    assert (r["recorded"], r["stopped"]) == (False, "UNKNOWN") and r["discover"]["blank"] is True and _captures(tmp_path) == []


def test_png_without_image_data_is_refused(tmp_path, dg):
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    b = png.read_bytes()
    png.write_bytes(b[:33] + b[-12:])                      # 서명+IHDR 뒤 바로 IEND
    with pytest.raises(ValueError):
        m.record_capture("p", sid, str(png), "abc1234")


def test_before_and_after_images_of_one_commit_both_remain(tmp_path, dg):
    """커밋 전 수정은 SHA 가 같다 → 같은 파일 이름에 덮어써 «수정 전» 그림이 사라지고 지문과 파일이 어긋났다."""
    from PIL import Image
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234")
    im = Image.open(png)
    im.putpixel((5, 5), (0, 200, 0))
    im.save(tmp_path / "after.png")
    m.record_capture("p", sid, str(tmp_path / "after.png"), "abc1234")
    recs = _captures(tmp_path)
    assert len({r["png"] for r in recs}) == 2 and all(m._sha256_file(r["png"]) == r["png_sha256"] for r in recs)


def test_broken_screen_list_is_not_silently_replaced(tmp_path, dg):
    m, _png = dg
    m.add_screen("p", "route", "/home", file="a.html")
    f = next(tmp_path.rglob("screens.json"))
    f.write_text(f.read_text(encoding="utf-8")[:-20], encoding="utf-8")
    broken = f.read_bytes()
    with pytest.raises(ValueError):
        m.add_screen("p", "route", "/next", file="b.html")
    assert f.read_bytes() == broken


@pytest.mark.parametrize("name,body", [("LICENSE", "MIT\n"), ("cfg.json", "{}\n"), ("a.yml", "a: 1\n")])
def test_settings_and_notices_are_not_screens(tmp_path, dg, name, body):
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file=name)["id"]
    r = m.record_discovered_capture("p", str(_make(tmp_path / "src", {**WEB, name: body})), sid, str(png), "web", "abc1234")
    assert (r["recorded"], r["stopped"]) == (False, "MISMATCH")


def test_png_with_damaged_pixels_is_refused(tmp_path, dg):
    """조각의 검사값은 맞는데 그림 내용을 풀 수 없는 PNG."""
    import struct
    import zlib
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    bad = b"not zlib data"
    chunk = struct.pack(">I", len(bad)) + b"IDAT" + bad + struct.pack(">I", zlib.crc32(b"IDAT" + bad))
    b = png.read_bytes()
    png.write_bytes(b[:33] + chunk + b[-12:])
    with pytest.raises(ValueError):
        m.record_capture("p", sid, str(png), "abc1234")


def test_blank_picture_is_marked_when_recorded_directly(tmp_path, dg):
    """capture-record 는 판별 없이 적는 종전 경로 — 막지 않되 빈 그림임을 기록에 남긴다."""
    from PIL import Image
    m, png = dg
    white = tmp_path / "w.png"
    Image.new("RGB", (32, 24), (255, 255, 255)).save(white)
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(white), "abc1234")
    m.record_capture("p", sid, str(png), "abc1235")
    assert [r.get("blank") for r in _captures(tmp_path)] == [True, None]


@pytest.mark.parametrize("other_temp", [False, True])
def test_screen_added_between_read_and_write_is_not_lost(tmp_path, dg, monkeypatch, other_temp):
    """목록을 읽은 바로 뒤에 다른 프로세스가 등록하는 순서를 만들어 본다 — 등록됐다고 답한 화면은 모두 남아야 한다."""
    m, _ = dg
    m.add_screen("p", "route", "/first")
    read, rcs = Path.read_text, []
    (tmp_path / "t2").mkdir()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **({k: str(tmp_path / "t2") for k in ("TEMP", "TMP", "TMPDIR")} if other_temp else {})}

    def read_then_other_adds(self, *a, **k):
        got = read(self, *a, **k)
        if self.name == "screens.json" and not rcs:
            rcs.append(None)
            rcs[0] = subprocess.run([sys.executable, "-X", "utf8", str(DG), "screens-add", "p", "--kind", "route", "--path", "/other"],
                                    capture_output=True, timeout=60, env=env)
        return got
    monkeypatch.setattr(Path, "read_text", read_then_other_adds)
    m.add_screen("p", "route", "/mine", file="a.html")
    kept = {s["path"] for s in m.load_screens("p").values()}
    assert (rcs[0].returncode, "다른 등록이 진행 중" in (rcs[0].stdout + rcs[0].stderr).decode("utf-8")) == (3, True), rcs
    assert kept == {"/first", "/mine"}


def test_unopenable_lock_is_not_reported_as_another_registration(tmp_path, dg):
    """잠금 파일을 열지 못하는데 «다른 등록이 진행 중 — 잠시 뒤 다시» 라고 5초 뒤 답해, 기다려도 풀리지 않았다."""
    (tmp_path / "rec" / ".screens.lock").mkdir(parents=True)
    with pytest.raises(ValueError, match="열 수 없음"):
        dg[0].add_screen("p", "route", "/a")


def test_capture_blocked_by_lock_is_not_told_to_register_again(tmp_path, dg, monkeypatch):
    """캡처 기록이 잠금에 막혔는데 «다시 등록» 하라고 안내했다 — 화면은 이미 등록돼 있고 다시 할 일은 캡처 기록이다."""
    m = dg[0]
    sys.path.insert(0, str(DG.parent / "lib"))
    try:
        import proc_lock
    finally:
        sys.path.pop(0)
    monkeypatch.setattr(proc_lock, "lock_state", lambda _: ("BUSY", None))
    monkeypatch.setattr(m.time, "monotonic", iter([0.0, 6.0]).__next__)
    with pytest.raises(ValueError) as e:
        m.record_capture("p", "s", "x.png", "abc1234")
    assert "캡처 기록" in str(e.value) and "다시 등록" not in str(e.value)


def test_window_capture_does_not_guess_between_several_windows():
    """제목이 맞는 창이 여럿인데 첫 창을 찍던 것 — 다른 업무 창이 찍힐 수 있다 (R800 «모호한 후보는 캡처하지 않는다»)."""
    src = (DG.parent / "capture-window.ps1").read_text(encoding="utf-8-sig")
    assert "[int]$Index = -1" in src
    guard, capture = src.index("$Index -lt 0 -and $cands.Count -gt 1"), src.index("[OrcaWin]::PrintWindow($w.Handle")
    assert guard < capture and "exit 5" in src[guard:guard + 400]


# ── 12-30 R800 21~22행: 렌더 환경을 캡처 기록에 잇고 같은 조건끼리만 비교 · 수정 반복 상한(기본 3)·진척 없음 = 보완 대기 ──
ENV = {"data": "fixture-1", "font": "Noto Sans KR 2.004", "dpi": "96", "renderer": "chromium 131.0", "theme": "light", "scroll": "0,0", "loading": "idle"}


def _policy(tmp_path, monkeypatch, **extra):
    man = tmp_path / "manifest.json"
    man.write_text(json.dumps({"design_review": {"rubric": {"a": 100}, "min_reviewers": 1, "pass_score": 90, **extra}}), encoding="utf-8")
    monkeypatch.setenv("DESIGN_REVIEW_MANIFEST", str(man))


def _shot(tmp_path, n):
    """n 마다 다른 그림 (한 가지 색이 아님)."""
    from PIL import Image
    p = tmp_path / f"shot{n}.png"
    im = Image.new("RGB", (32, 24), (10, 20, 30))
    im.putpixel((n % 32, 1 + n // 32), (200, 10 * (n % 20), 0))
    im.save(p)
    return str(p)


def _loop_of(m, tmp_path, rounds, env=ENV, sha="abc1234"):
    """수정 전 1장 + 회차마다 다른 그림 rounds 장."""
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, _shot(tmp_path, 0), sha, env=env)
    for n in range(1, rounds + 1):
        m.record_capture("p", sid, _shot(tmp_path, n), sha, env=env, round=n)
    return sid


def test_render_environment_is_written_only_when_given(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234")
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env={"dpi": 96, "theme": "dark", "font": "unknown"}, round=1)
    old, new = _captures(tmp_path)
    assert "render_env" not in old and "round" not in old
    assert (new["render_env"], new["round"]) == ({"dpi": "96", "theme": "dark"}, 1)


def test_same_conditions_are_comparable_but_not_a_quality_verdict(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    r = m.compare_captures("p", _loop_of(m, tmp_path, 1))
    assert (r["status"], r["differs"], r["unknown"], r["hold"], r["rounds"], r["quality"]) == ("COMPARABLE", [], [], [], 1, "NOT_JUDGED")


@pytest.mark.parametrize("change,status,key", [
    ({"dpi": "144"}, "NOT_COMPARABLE", "dpi"), ({"renderer": "chromium 132.0"}, "NOT_COMPARABLE", "renderer"),
    ({"theme": "dark"}, "NOT_COMPARABLE", "theme"), ({"data": "fixture-2"}, "NOT_COMPARABLE", "data"),
    ({"font": "Malgun"}, "NOT_COMPARABLE", "font"), ({"scroll": "0,400"}, "NOT_COMPARABLE", "scroll"), ({"loading": "busy"}, "NOT_COMPARABLE", "loading"),
])
def test_one_different_condition_makes_the_pair_not_comparable(tmp_path, dg, monkeypatch, change, status, key):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, _shot(tmp_path, 0), "abc1234", env=ENV)
    out = m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env={**ENV, **change}, round=1)
    assert (out["compare"]["status"], out["compare"]["differs"]) == (status, [key])


@pytest.mark.parametrize("kw,key", [({"viewport": "390x844"}, "viewport"), ({"state": "error"}, "state")])
def test_different_viewport_or_state_is_not_comparable(tmp_path, dg, monkeypatch, kw, key):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, _shot(tmp_path, 0), "abc1234", env=ENV)
    out = m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env=ENV, round=1, **kw)
    assert (out["compare"]["status"], out["compare"]["differs"]) == ("NOT_COMPARABLE", [key])


@pytest.mark.parametrize("before,after,unknown", [
    (None, None, list(ENV)),                                       # 환경을 한 번도 주지 않음
    (ENV, {k: v for k, v in ENV.items() if k != "font"}, ["font"]),      # 한쪽에서 한 항목이 빠짐
    ({**ENV, "dpi": "UNKNOWN"}, ENV, ["dpi"]),                     # 모른다고 적음
])
def test_condition_nobody_stated_is_unknown_not_same(tmp_path, dg, monkeypatch, before, after, unknown):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, _shot(tmp_path, 0), "abc1234", env=before)
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env=after, round=1)
    r = m.compare_captures("p", sid)
    assert (r["status"], r["unknown"]) == ("UNKNOWN", unknown)


def test_fourth_round_waits_for_help_and_is_not_a_pass(tmp_path, dg, monkeypatch):
    """기본 3회까지는 계속 · 4회째는 평가가 만점이어도 보완 대기."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 3)
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    three = (m.compare_captures("p", sid)["status"], m.score_product("p", "abc1234", {"a": 100}, 1)["status"])
    m.record_capture("p", sid, _shot(tmp_path, 4), "abc1234", env=ENV, round=4)
    rec = m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    c, s = m.compare_captures("p", sid), m.score_product("p", "abc1234", {"a": 100}, 1)
    assert three == ("COMPARABLE", "PASS")
    assert (c["status"], c["rounds"], c["max_rounds"], c["rounds_left"], rec["capture_round"]) == ("HOLD", 4, 3, 0, 4)
    assert (s["status"], s["score"], list(s["hold"])) == ("HOLD", 100.0, [sid])
    assert m.main(["score", "p", "--sha", "abc1234"]) == 1


def test_round_limit_comes_from_the_existing_settings_file(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch, max_rounds=1)
    m, _ = dg
    assert m.compare_captures("p", _loop_of(m, tmp_path, 2))["status"] == "HOLD"


@pytest.mark.parametrize("bad", [0, -1, True, "3", 2.5, None])
def test_broken_round_limit_is_an_error_not_the_default(tmp_path, dg, monkeypatch, bad):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 1)
    _policy(tmp_path, monkeypatch, max_rounds=bad)
    with pytest.raises(ValueError):
        m.compare_captures("p", sid)
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "ERROR"
    assert m.main(["capture-compare", "p", sid]) == 3


def test_same_picture_after_a_fix_is_no_progress(tmp_path, dg, monkeypatch):
    """고쳤다는데 그림이 그대로 — 같은 커밋이어도 회차로 남고 보완 대기."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 1)
    out = m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env=ENV, round=2)
    assert out["recorded"] is True and out["compare"]["status"] == "HOLD" and "진척 없음" in out["compare"]["hold"][0]
    assert [r.get("round") for r in _captures(tmp_path)] == [None, 1, 2]
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "HOLD"


def test_going_back_to_the_first_picture_is_no_progress(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 1)
    out = m.record_capture("p", sid, _shot(tmp_path, 0), "abc1234", env=ENV, round=2)
    assert out["recorded"] is True and out["compare"]["status"] == "HOLD"


def test_repeating_the_same_call_does_not_add_a_round(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 2)
    again = m.record_capture("p", sid, _shot(tmp_path, 2), "abc1234", env=ENV, round=2)
    assert again["recorded"] is False and m.compare_captures("p", sid)["rounds"] == 2


def test_same_round_recorded_at_the_same_time_is_kept_once(tmp_path, dg, monkeypatch):
    """기록을 읽은 바로 뒤에 다른 프로세스가 같은 회차를 기록하면 둘 다 남아, 고친 그림이 «진척 없음» 으로 보류됐다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)
    read, rcs, png = m._jsonl, [], _shot(tmp_path, 1)

    def read_then_other_records(p):
        got = read(p)
        if not rcs:
            rcs.append(None)
            rcs[0] = subprocess.run([sys.executable, "-X", "utf8", str(DG), "capture-record", "p", sid, png, "--sha", "abc1234", "--round", "1",
                                     "--env", json.dumps(ENV)], capture_output=True, timeout=60).returncode
        return got
    monkeypatch.setattr(m, "_jsonl", read_then_other_records)
    out = m.record_capture("p", sid, png, "abc1234", env=ENV, round=1)
    assert (rcs, [r.get("round") for r in _captures(tmp_path)], out["compare"]["status"]) == ([3], [None, 1], "COMPARABLE")


def test_rounds_recorded_under_one_number_are_still_counted(tmp_path, dg, monkeypatch):
    """회차 번호를 올리지 않고 계속 찍어도 상한을 피하지 못한다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 1)
    for n in (2, 3, 4):
        m.record_capture("p", sid, _shot(tmp_path, n), "abc1234", env=ENV, round=1)
    r = m.compare_captures("p", sid)
    assert (r["status"], r["rounds"]) == ("HOLD", 4)


@pytest.mark.parametrize("kw", [{"env": {"zoom": "1"}}, {"env": {"dpi": ""}}, {"env": {"dpi": True}}, {"env": ["dpi"]}, {"env": {"theme": {"a": 1}}},
                                {"round": 0}, {"round": -1}, {"round": True}, {"round": "2"}, {"round": 100}])
def test_bad_environment_or_round_is_refused_and_nothing_is_written(tmp_path, dg, monkeypatch, kw):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234")
    with pytest.raises(ValueError):
        m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", **kw)
    assert len(_captures(tmp_path)) == 1 and len(list((tmp_path / "png").rglob("*.png"))) == 1


def test_round_needs_a_before_capture(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    with pytest.raises(ValueError):
        m.record_capture("p", sid, str(png), "abc1234", round=1)             # 수정 전 캡처가 없음
    assert _captures(tmp_path) == [] and not list((tmp_path / "png").rglob("*.png"))


def test_old_records_and_a_torn_line_do_not_become_rounds(tmp_path, dg, monkeypatch):
    """새 항목이 없는 옛 기록은 저마다 «수정 전» — 섞여 있어도 회차로 세지 않고, 끊긴 줄은 건너뛴다."""
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    for n, sha in enumerate(("old0001", "old0002", "old0003", "old0004", "old0005")):
        m.record_capture("p", sid, _shot(tmp_path, 10 + n), sha)
    m.record_review("p", sid, "old0005", "uiux", {"a": 100}, {"a": 100})
    assert m.compare_captures("p", sid)["status"] == "UNKNOWN" and m.score_product("p", "old0005", {"a": 100}, 1)["status"] == "PASS"
    with open(next(tmp_path.rglob("captures.jsonl")), "ab") as f:
        f.write(b'{"ts": "2026-12-30", "screen_id": "' + sid.encode() + b'", "round": 9')
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env=ENV)
    out = m.record_capture("p", sid, _shot(tmp_path, 2), "abc1234", env=ENV, round=1)
    assert (out["compare"]["status"], out["compare"]["rounds"]) == ("COMPARABLE", 1)
    assert m.compare_captures("p", sid, sha="old0005")["status"] == "UNKNOWN"


def test_rounds_written_at_the_same_time_all_remain(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234", env=ENV)
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", str(DG), "capture-record", "p", sid, _shot(tmp_path, n), "--sha", "abc1234", "--round", str(n),
                            "--env", json.dumps(ENV)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in range(1, 7)]
    assert [p.wait(timeout=120) for p in ps] == [0] * 6, [p.stderr.read() for p in ps]
    lines = next(tmp_path.rglob("captures.jsonl")).read_text(encoding="utf-8").splitlines()
    assert sorted(json.loads(x).get("round") or 0 for x in lines) == [0, 1, 2, 3, 4, 5, 6]
    assert m.compare_captures("p", sid)["rounds"] == 6


def test_slow_text_reading_does_not_hold_the_record_lock(tmp_path, dg, monkeypatch):
    """01-02 게이트 실측: 동시 기록 6건 중 1건이 종료 코드 3 — 글자 인식(최대 60초)을 잠금 안에서 돌려 5초만 기다리는 쪽이 포기했다."""
    from concurrent.futures import ThreadPoolExecutor
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234", env=ENV)
    monkeypatch.setattr(m, "_personal_in_image", lambda p: time.sleep(3) or "none")
    with ThreadPoolExecutor(4) as ex:
        done = list(ex.map(lambda n: m.record_capture("p", sid, _shot(tmp_path, n), "abc1234", env=ENV, round=n), range(1, 5)))
    assert all(r["recorded"] for r in done)
    assert sorted(r.get("round") or 0 for r in _captures(tmp_path)) == [0, 1, 2, 3, 4]


@pytest.mark.parametrize("slow", ["_is_blank", "_png_size"])
def test_slow_picture_check_does_not_hold_the_record_lock(tmp_path, dg, monkeypatch, slow):
    """01-02: 큰 그림을 살펴보는 일(온전한지·빈 그림인지)이 잠금 안에서 두 번 돌아 동시 기록이 더 많이 거부됐다."""
    from concurrent.futures import ThreadPoolExecutor
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234", env=ENV)
    real = getattr(m, slow)
    monkeypatch.setattr(m, slow, lambda p: time.sleep(3) or real(p))
    monkeypatch.setattr(m, "_personal_in_image", lambda p: "none")
    with ThreadPoolExecutor(4) as ex:
        done = list(ex.map(lambda n: m.record_capture("p", sid, _shot(tmp_path, n), "abc1234", env=ENV, round=n), range(1, 5)))
    assert all(r["recorded"] for r in done)


def test_picture_changed_while_it_was_being_read_is_not_recorded(tmp_path, dg, monkeypatch):
    import shutil
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    monkeypatch.setattr(m, "_personal_in_image", lambda p: shutil.copyfile(_shot(tmp_path, 9), p) and "none")
    with pytest.raises(ValueError, match="바뀜"):
        m.record_capture("p", sid, str(png), "abc1234", env=ENV)
    assert _captures(tmp_path) == []


def test_unmeasured_blank_check_does_not_skip_the_personal_check(tmp_path, dg, monkeypatch):
    """01-02: Pillow 가 없어 빈 그림인지 모를 때 글자를 읽지도 않고 personal_check=none 으로 적던 것."""
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    monkeypatch.setattr(m, "_is_blank", lambda p: "UNMEASURED")
    monkeypatch.setattr(m, "_personal_in_image", lambda p: "found")
    with pytest.raises(ValueError, match="전화"):
        m.record_capture("p", sid, str(png), "abc1234", env=ENV)
    monkeypatch.setattr(m, "_personal_in_image", lambda p: "unknown")
    assert m.record_capture("p", sid, str(png), "abc1234", env=ENV)["record"]["personal_check"] == "unknown"


def test_compare_command_exit_codes_and_key_value_environment(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    kv = ";".join(f"{k}={v}" for k, v in ENV.items())
    assert m.main(["capture-compare", "p", sid]) == 3                                              # 캡처 없음 = 모름
    assert m.main(["capture-record", "p", sid, str(png), "--sha", "abc1234", "--env", kv]) == 0
    assert m.main(["capture-record", "p", sid, _shot(tmp_path, 1), "--sha", "abc1234", "--env", json.dumps(ENV), "--round", "1"]) == 0
    assert m.main(["capture-compare", "p", sid]) == 0
    assert m.main(["capture-compare", "p", sid, "--resource-short"]) == 1                          # 자원 부족 = 보완 대기
    assert m.main(["capture-record", "p", sid, _shot(tmp_path, 2), "--sha", "abc1234", "--env", "dpi", "--round", "2"]) == 3
    assert m.main(["capture-record", "p", sid, _shot(tmp_path, 2), "--sha", "abc1234", "--round", "두번"]) == 3
    assert m.main(["capture-record", "p", sid, _shot(tmp_path, 2), "--sha", "abc1234", "--env", "{깨짐", "--round", "2"]) == 3
    assert m.main(["capture-record", "p", sid, _shot(tmp_path, 2), "--sha", "abc1234", "--env", "theme=dark", "--round", "2"]) == 0
    assert m.main(["capture-compare", "p", sid]) == 3                                              # 환경이 다름
    assert [r.get("round") for r in _captures(tmp_path)] == [None, 1, 2]


def test_discover_record_passes_environment_and_round(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="index.html")["id"]
    src = str(_make(tmp_path / "src", WEB))
    m.record_discovered_capture("p", src, sid, str(png), "web", "abc1234", env=ENV)
    r = m.record_discovered_capture("p", src, sid, _shot(tmp_path, 1), "web", "abc1234", env=ENV, round=1)
    assert r["compare"]["status"] == "COMPARABLE" and _captures(tmp_path)[1]["render_env"] == ENV


# ── 12-30 독립 검토 반례 3건 ──
def test_picture_changed_back_is_recorded_as_the_latest(tmp_path, dg):
    """같은 커밋에서 A→B→A — 세 번째가 «같은 지문» 으로 생략돼 최신이 B 로 남았다."""
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    a, b = str(png), _shot(tmp_path, 1)
    got = [m.record_capture("p", sid, x, "abc1234")["recorded"] for x in (a, b, a, a)]
    assert got == [True, True, True, False]
    assert m._captures_for("p", "abc1234")[sid]["png_sha256"] == m._sha256_file(a)


@pytest.mark.parametrize("blank", [True, "UNMEASURED"])
def test_blank_picture_with_full_marks_is_not_a_pass(tmp_path, dg, monkeypatch, blank):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    monkeypatch.setattr(m, "_is_blank", lambda p: blank)
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234")
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert (r["status"], r.get("score"), r["unverified"], r.get("blank")) == ("PARTIAL", None, [sid], [sid])


def test_old_record_without_the_blank_field_scores_as_before(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    m.record_capture("p", sid, str(png), "abc1234")
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert (r["status"], r["score"]) == ("PASS", 100.0) and "blank" not in r and "hold" not in r


@pytest.mark.parametrize("rows", [1, 23, 23.5, 0.5])
def test_png_short_of_pixels_leaves_no_copied_file(tmp_path, dg, rows):
    """조각과 검사값은 온전한데 픽셀이 모자란 PNG — 줄 중간에서 끊기면 거절은 되지만 복사된 그림이 기록 없이 남았고, 줄 단위로 모자라면 기록까지 됐다."""
    import struct
    import zlib
    m, png = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    b = png.read_bytes()
    short = zlib.compress(((b"\x00" + b"\x01\x02\x03" * 32) * 24)[:int(97 * rows)])
    chunk = struct.pack(">I", len(short)) + b"IDAT" + short + struct.pack(">I", zlib.crc32(b"IDAT" + short))
    png.write_bytes(b[:33] + chunk + b[-12:])
    with pytest.raises((ValueError, OSError)) as e:
        m.record_capture("p", sid, str(png), "abc1234")
    assert _captures(tmp_path) == [] and not list((tmp_path / "png").rglob("*.png")) and e.type is ValueError


def test_each_screen_size_counts_its_own_rounds(tmp_path, dg, monkeypatch):
    """PC 폭과 모바일 폭을 번갈아 찍으면 회차가 합쳐져 두 번 고친 화면이 «상한 초과» 가 되고, 서로 다른 폭끼리 전후를 비교했다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    n, wide, narrow = iter(range(1, 9)), "1440x900", "390x844"
    for rnd in (None, 1, 2):
        for vp in (wide, narrow):
            m.record_capture("p", sid, _shot(tmp_path, next(n)), "abc1234", vp, env=ENV, round=rnd)
    c = m.compare_captures("p", sid)
    assert (c["status"], c["rounds"], c["before"]["viewport"], c["after"]["viewport"]) == ("COMPARABLE", 2, narrow, narrow)


def test_hold_on_one_screen_size_is_not_hidden_by_another(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    same = _shot(tmp_path, 1)
    m.record_capture("p", sid, same, "abc1234", "390x844", env=ENV)
    m.record_capture("p", sid, same, "abc1234", "390x844", env=ENV, round=1)      # 모바일 폭은 진척 없음
    m.record_capture("p", sid, _shot(tmp_path, 2), "abc1234", "1440x900", env=ENV)
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert r["status"] == "HOLD" and sid in r["hold"]


def test_new_before_picture_does_not_silently_clear_a_hold(tmp_path, dg, monkeypatch):
    """보완 대기인 화면을 --round 없이 다시 찍으면 횟수가 0 으로 돌아가 합격이 됐다 — 이유를 적은 --restart 만 새 반복이다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 1)
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env=ENV, round=2)         # 진척 없음
    n = len(_captures(tmp_path))
    with pytest.raises(ValueError):
        m.record_capture("p", sid, _shot(tmp_path, 5), "abc1234", env=ENV)
    with pytest.raises(ValueError):
        m.record_capture("p", sid, _shot(tmp_path, 5), "abc1234", env=ENV, restart=" ")
    assert len(_captures(tmp_path)) == n and m.compare_captures("p", sid)["status"] == "HOLD"
    m.record_capture("p", sid, _shot(tmp_path, 5), "abc1234", env=ENV, restart="요구가 바뀜")
    assert _captures(tmp_path)[-1]["restart"] == "요구가 바뀜"
    m.record_capture("p", sid, _shot(tmp_path, 6), "abc1234", env=ENV)                   # 새 반복의 «전» 은 다시 찍어도 된다


def test_another_size_can_start_while_one_is_in_a_loop(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 1)
    assert m.record_capture("p", sid, _shot(tmp_path, 3), "abc1234", "390x844", env=ENV)["recorded"] is True


def test_capture_record_writes_the_real_size_when_not_given(tmp_path, dg, monkeypatch):
    """크기를 안 주면 1440x900 으로 적어 크기가 다른 전후 그림이 «같은 조건» 이 됐다."""
    from PIL import Image
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    big = tmp_path / "big.png"
    im = Image.new("RGB", (800, 600), (1, 2, 3))
    im.putpixel((5, 5), (200, 0, 0))
    im.save(big)
    env = json.dumps(ENV)
    assert m.main(["capture-record", "p", sid, _shot(tmp_path, 0), "--sha", "abc1234", "--env", env]) == 0
    assert m.main(["capture-record", "p", sid, str(big), "--sha", "abc1234", "--env", env, "--round", "1"]) == 0
    c = m.compare_captures("p", sid)
    assert (c["status"], c["differs"]) == ("NOT_COMPARABLE", ["viewport"])


@pytest.mark.parametrize("bad", [["--round=1"], ["--rounds", "1"], ["--round", "1", "--round", "2"]])
def test_unknown_or_repeated_option_is_refused(tmp_path, dg, monkeypatch, bad):
    """모르는 옵션을 무시해 `--round=1` 재캡처가 새 «수정 전» 으로 적혔다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)
    assert m.main(["capture-record", "p", sid, _shot(tmp_path, 1), "--sha", "abc1234"] + bad) == 3
    assert len(_captures(tmp_path)) == 1


def test_blank_picture_of_one_size_is_not_hidden_by_another(tmp_path, dg, monkeypatch):
    from PIL import Image
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    white = tmp_path / "white.png"
    Image.new("RGB", (390, 844), (255, 255, 255)).save(white)
    m.record_capture("p", sid, str(white), "abc1234", "390x844")
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", "1440x900")
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert (r["status"], r.get("blank")) == ("PARTIAL", [sid])


def test_restart_with_the_first_picture_is_recorded(tmp_path, dg, monkeypatch):
    """처음 그림으로 되돌려 새로 시작하면 «같은 지문» 이라며 생략돼 횟수도 이유도 남지 않았다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0, sha="c1")
    m.record_capture("p", sid, _shot(tmp_path, 1), "c2", env=ENV, round=1)
    assert m.record_capture("p", sid, _shot(tmp_path, 0), "c1", env=ENV, restart="되돌림")["recorded"] is True
    assert m.compare_captures("p", sid)["rounds"] == 0


def test_bad_round_limit_stops_before_anything_is_written(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)
    _policy(tmp_path, monkeypatch, max_rounds=0)
    with pytest.raises(ValueError):
        m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env=ENV, round=1)
    assert len(_captures(tmp_path)) == 1


WIDE, NARROW = "1440x900", "390x844"


def _two_sizes(m, tmp_path):
    """먼저 찍은 넓은 폭은 진척이 없고, 나중에 찍은 좁은 폭은 고쳐진 화면."""
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    for vp, before, after in ((WIDE, 1, 1), (NARROW, 2, 3)):
        m.record_capture("p", sid, _shot(tmp_path, before), "abc1234", vp, env=ENV)
        m.record_capture("p", sid, _shot(tmp_path, after), "abc1234", vp, env=ENV, round=1)
    return sid


@pytest.mark.parametrize("opts,code", [
    ([], 0), (["--viewport", NARROW], 0), (["--viewport", WIDE], 1), (["--viewport", WIDE, "--state", "default"], 1),
    (["--state", "nope"], 3), (["--viewport", "10x10"], 3), (["--viewport", WIDE, "--sha", "other"], 3), (["--masked"], 3)])
def test_compare_answers_for_the_size_that_was_asked(tmp_path, dg, monkeypatch, opts, code):
    """--viewport·--state 를 말없이 무시하고 마지막에 찍은 크기의 «비교 가능» 을 답했다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    assert m.main(["capture-compare", "p", _two_sizes(m, tmp_path)] + opts) == code


def test_compare_for_a_size_without_its_own_before_does_not_answer_for_another(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)                                                                 # 32x24 의 수정 전
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", NARROW, env=ENV, round=1)
    m.record_capture("p", sid, _shot(tmp_path, 2), "abc1234", env=ENV, round=2)
    c = m.compare_captures("p", sid, view=(NARROW, "default"))
    assert (c["status"], c["after"]["viewport"], c["differs"]) == ("NOT_COMPARABLE", NARROW, ["viewport"])


def _plain_sizes(m, tmp_path):
    sid = m.add_screen("p", "route", "/home", file="a.html")["id"]
    for n, vp in ((1, WIDE), (2, NARROW)):
        m.record_capture("p", sid, _shot(tmp_path, n), "abc1234", vp, masked=vp == WIDE)
    return sid


def test_size_nobody_reviewed_keeps_the_screen_unverified(tmp_path, dg, monkeypatch):
    """두 폭을 찍고 마지막 폭만 평가해도 범위 100%·PASS 였다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _plain_sizes(m, tmp_path)
    score = ["review-record", "p", sid, "--sha", "abc1234", "--by", "uiux", "--scores"]
    assert m.main(score + ['{"a": 100}']) == 0
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert (r["status"], r["coverage"]["pct"], r["unverified_views"]) == ("PARTIAL", 0.0, [{"screen_id": sid, "viewport": WIDE, "state": "default"}])
    assert m.main(score + ['{"a": 40}', "--viewport", WIDE]) == 0
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert (r["status"], r["score"], r["coverage"]["pct"]) == ("FAIL", 40.0, 100.0)                # 낮은 쪽을 평균이 가리지 않는다
    assert m.main(score + ['{"a": 95}', "--viewport", WIDE]) == 0
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "PASS"
    assert m.main(score + ['{"a": 95}', "--viewport", "10x10"]) == 3


def test_review_written_before_sizes_were_kept_counts_only_for_its_picture(tmp_path, dg, monkeypatch):
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _plain_sizes(m, tmp_path)
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    log = m._pdir("p") / "reviews.jsonl"
    old = {k: v for k, v in m._jsonl(log)[0].items() if k not in ("viewport", "state")}
    log.write_text(json.dumps(old) + "\n", encoding="utf-8")
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert (r["status"], [v["viewport"] for v in r["unverified_views"]]) == ("PARTIAL", [WIDE])


def test_review_pack_lists_every_size(tmp_path, dg, monkeypatch):
    """마지막에 찍은 폭만 실려, 가린 넓은 폭이 외부 전달 목록에서 빠지고 평가할 크기도 알 수 없었다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _plain_sizes(m, tmp_path)
    pack = m.build_pack("p", "abc1234")
    assert sorted(v["viewport"] for v in pack["views"]) == [WIDE, NARROW]
    assert [e["viewport"] for e in pack["external"]] == [WIDE] and pack["excluded_unmasked"] == [sid]


def test_shortage_recorded_with_the_round_is_not_a_pass(tmp_path, dg, monkeypatch):
    """자원이 모자라 멈춘 화면이 비교 답에서만 보완 대기이고 점수는 합격이었다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)
    args = ["capture-record", "p", sid, _shot(tmp_path, 1), "--sha", "abc1234", "--env", json.dumps(ENV)]
    assert m.main(args + ["--resource-short"]) == 3 and len(_captures(tmp_path)) == 1                # 회차 없이는 안 받는다
    assert m.main(args + ["--round", "1"]) == 0
    assert m.main(args + ["--round", "1", "--resource-short"]) == 0 and len(_captures(tmp_path)) == 3
    c = m.compare_captures("p", sid)
    assert (c["rounds"], c["hold"]) == (1, ["자원 부족 (캡처 기록에 남음)"])                           # 표시만 더한 것은 새 회차도 «진척 없음» 도 아니다
    m.record_capture("p", sid, _shot(tmp_path, 2), "abc1234", env=ENV, round=2, resource_short=True)
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    assert m.main(["capture-compare", "p", sid]) == 1
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "HOLD"
    m.record_capture("p", sid, _shot(tmp_path, 3), "abc1234", env=ENV, round=3)                      # 이어서 고치면 풀린다
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "PASS"


@pytest.mark.parametrize("after,status,unknown", [({**ENV, "dpi": "144"}, "HOLD", False), (None, "PASS", True), (ENV, "PASS", False)])
def test_pair_taken_under_other_conditions_is_not_a_pass(tmp_path, dg, monkeypatch, after, status, unknown):
    """전후 배율이 달라 비교할 수 없는 화면도 점수는 합격이었다 · 조건을 모르는 것은 적기만 한다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", env=after, round=1)
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    r = m.score_product("p", "abc1234", {"a": 100}, 1)
    assert (r["status"], sid in r.get("compare_unknown", {})) == (status, unknown)


def test_taller_picture_does_not_restart_the_count(tmp_path, dg, monkeypatch):
    """전체 페이지 그림은 고치면 높이가 바뀐다 — 크기를 안 밝힌 기록이 «새 크기의 수정 전» 이 돼 횟수가 0 부터 다시 세어졌다."""
    from PIL import Image
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 1)
    tall = tmp_path / "tall.png"
    im = Image.new("RGB", (32, 25), (1, 2, 3))
    im.putpixel((5, 5), (200, 0, 0))
    im.save(tall)
    args = ["capture-record", "p", sid, str(tall), "--sha", "abc1234"]
    assert m.main(args) == 3 and len(_captures(tmp_path)) == 2
    assert m.main(args + ["--viewport", "32x25"]) == 0


@pytest.mark.parametrize("dot,blank", [((0, 0, 0, 255), False), ((9, 9, 9, 0), True), (None, True)])
def test_transparent_picture_is_blank_only_when_nothing_shows(tmp_path, dg, dot, blank):
    """투명 바탕의 검은 글자는 보이는 내용이다 — 투명도를 버리면 전부 검정으로 읽혀 빈 그림이 됐다."""
    from PIL import Image
    im = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    if dot:
        im.putpixel((3, 3), dot)
    im.save(tmp_path / "t.png")
    assert dg[0]._is_blank(str(tmp_path / "t.png")) is blank


@pytest.mark.parametrize("ch", ["\u2028", "\u0085", "\x1e"])
def test_record_with_an_unusual_line_mark_is_read_back(tmp_path, dg, ch):
    p = tmp_path / "x.jsonl"
    dg[0]._append(p, {"v": f"a{ch}b"})
    assert dg[0]._jsonl(p) == [{"v": f"a{ch}b"}]


def test_registering_waits_for_a_reader(tmp_path, dg):
    """다른 쪽이 목록을 읽는 순간이면 Windows 에서 등록이 PermissionError 로 실패했다."""
    import threading
    m, _ = dg
    m.add_screen("p", "route", "/a")
    h = open(m._pdir("p") / "screens.json", encoding="utf-8")
    t = threading.Timer(0.4, h.close)
    t.start()
    try:
        m.add_screen("p", "route", "/b")
    finally:
        t.join()
    assert len(m.load_screens("p")) == 2


def test_picture_too_large_to_open_is_an_input_error(tmp_path, dg, monkeypatch):
    from PIL import Image
    p = _shot(tmp_path, 1)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1)
    with pytest.raises(ValueError, match="DecompressionBombError"):
        dg[0]._is_blank(p)


@pytest.mark.parametrize("rounds,status", [(4, "HOLD"), (2, "PASS")])
def test_hold_of_an_earlier_commit_is_not_escaped_by_another_size(tmp_path, dg, monkeypatch, rounds, status):
    """상한을 넘긴 화면을 다음 커밋에서 다른 크기로만 찍으면 합격이었다 · 멈추지 않은 크기는 그대로 둔다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, rounds)
    m.record_capture("p", sid, _shot(tmp_path, 9), "def5678", viewport="33x24", env=ENV)
    m.record_review("p", sid, "def5678", "uiux", {"a": 100}, {"a": 100})
    assert m.score_product("p", "def5678", {"a": 100}, 1)["status"] == status
    m.record_capture("p", sid, _shot(tmp_path, 8), "def5678", env=ENV, restart="설계를 바꿔 새로 시작")      # 그 크기를 다시 찍으면 풀린다
    for v in ("32x24", "33x24"):
        m.record_review("p", sid, "def5678", "uiux", {"a": 100}, {"a": 100}, viewport=v)
    assert m.score_product("p", "def5678", {"a": 100}, 1)["status"] == "PASS"


def test_maker_cannot_pass_its_own_screen(tmp_path, dg, monkeypatch):
    """R800 «제작자 자체 합격 금지» — 이름만 적으면 만든 역할의 평가로도 합격이었다 · 이미 남은 기록도 세지 않는다."""
    m, _ = dg
    _policy(tmp_path, monkeypatch)
    sid = _loop_of(m, tmp_path, 0)
    m.record_review("p", sid, "abc1234", "frontend", {"a": 100}, {"a": 100})          # 선언이 없으면 종전대로 받는다
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "PASS"
    _policy(tmp_path, monkeypatch, makers=["frontend", "designer"])
    with pytest.raises(ValueError, match="만드는 역할"):
        m.record_review("p", sid, "abc1234", " Frontend", {"a": 100}, {"a": 100})
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "PARTIAL"
    m.record_review("p", sid, "abc1234", "uiux", {"a": 100}, {"a": 100})
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "PASS"


@pytest.mark.parametrize("second,other", [({"env": {**ENV, "theme": "dark"}}, "33x24"), ({"viewport": "33x24"}, "32x24")])
def test_unlike_pair_of_an_earlier_commit_is_not_escaped_by_another_size(tmp_path, dg, monkeypatch, second, other):
    """전후 조건이 달라 멈춘 화면도 다음 커밋에서 다른 크기로만 찍으면 합격이었다."""
    _policy(tmp_path, monkeypatch)
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)
    m.record_capture("p", sid, _shot(tmp_path, 1), "abc1234", round=1, **{"env": ENV, **second})
    m.record_capture("p", sid, _shot(tmp_path, 9), "def5678", viewport=other, env=ENV)
    m.record_review("p", sid, "def5678", "uiux", {"a": 100}, {"a": 100})
    assert m.score_product("p", "def5678", {"a": 100}, 1)["status"] == "HOLD"


def test_shipped_declaration_names_the_makers(dg, monkeypatch):
    monkeypatch.delenv("DESIGN_REVIEW_MANIFEST", raising=False)
    assert dg[0]._makers() == {"frontend", "designer"}


def test_one_reviewer_spelled_two_ways_is_one_person(tmp_path, dg, monkeypatch):
    """uiux·UIUX 두 건이면 혼자서 평가자 2명을 채워 합격이었다."""
    m, _ = dg
    _policy(tmp_path, monkeypatch)
    sid = _loop_of(m, tmp_path, 0)
    rounds = [m.record_review("p", sid, "abc1234", by, {"a": 100}, {"a": 100})["round"] for by in ("uiux", "UIUX", " uiux")]
    assert (rounds, m.score_product("p", "abc1234", {"a": 100}, 2)["status"]) == ([1, 2, 3], "PARTIAL")
    m.record_review("p", sid, "abc1234", "qa", {"a": 100}, {"a": 100})
    assert m.score_product("p", "abc1234", {"a": 100}, 2)["status"] == "PASS"


def test_score_that_is_not_a_number_is_refused(tmp_path, dg):
    m, _ = dg
    sid = _loop_of(m, tmp_path, 0)
    with pytest.raises(ValueError, match="범위"):
        m.record_review("p", sid, "abc1234", "uiux", {"a": float("nan")}, {"a": 100})


@pytest.mark.parametrize("by", ["exec_orch:frontend", "front\u200bend", "ＦＲＯＮＴＥＮＤ", "frontend\u00a0"])
def test_maker_name_in_another_shape_is_still_the_maker(tmp_path, dg, monkeypatch, by):
    m, _ = dg
    _policy(tmp_path, monkeypatch, makers=["frontend"])
    sid = _loop_of(m, tmp_path, 0)
    with pytest.raises(ValueError, match="만드는 역할"):
        m.record_review("p", sid, "abc1234", by, {"a": 100}, {"a": 100})


@pytest.mark.parametrize("makers", ["frontend, designer", None, [""], [1]])
def test_malformed_makers_is_an_error_not_an_open_door(tmp_path, dg, monkeypatch, makers):
    """글자 하나로 적으면 알림 없이 차단이 꺼져 만든 역할의 평가로 합격이 됐다."""
    m, _ = dg
    _policy(tmp_path, monkeypatch)
    sid = _loop_of(m, tmp_path, 0)
    m.record_review("p", sid, "abc1234", "frontend", {"a": 100}, {"a": 100})
    _policy(tmp_path, monkeypatch, makers=makers)
    assert m.score_product("p", "abc1234", {"a": 100}, 1)["status"] == "ERROR"


def test_registering_many_products_leaves_one_lock_file(tmp_path, dg, monkeypatch):
    """제품마다 잠금 파일을 만들어 임시 폴더에 2,609개가 쌓였다."""
    for n in range(3):
        dg[0].add_screen(f"p{n}", "route", "/a")
    assert [p.name for p in tmp_path.rglob("*.lock")] == [".screens.lock"]


def test_list_is_not_lost_when_a_second_read_fails(tmp_path, dg, monkeypatch):
    """깨졌는지 본 뒤 다시 읽다가 실패하면 빈 목록으로 보고 덮어 등록한 화면이 사라졌다."""
    m, _ = dg
    m.add_screen("p", "route", "/a")
    read, seen = Path.read_text, []

    def second_read_fails(self, *a, **k):
        if self.name == "screens.json":
            seen.append(1)
            if len(seen) > 1:
                raise OSError("두 번째 읽기 실패")
        return read(self, *a, **k)
    with monkeypatch.context() as mp:
        mp.setattr(Path, "read_text", second_read_fails)
        m.add_screen("p", "route", "/b")
    assert len(json.loads((m._pdir("p") / "screens.json").read_text(encoding="utf-8"))) == 2
