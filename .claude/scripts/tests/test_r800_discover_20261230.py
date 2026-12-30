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
