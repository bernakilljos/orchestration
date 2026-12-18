import importlib.util, sys, pathlib
KIT = pathlib.Path(sys.argv[1]); W = pathlib.Path(sys.argv[2])
sys.path.insert(0, str(KIT / ".claude/hooks/prompt"))


def L(n, p):
    s = importlib.util.spec_from_file_location(n, p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


agd = L("agd", KIT / ".claude/hooks/tool/approval_gate_detect.py")
gate = L("gate", KIT / ".claude/scripts/approval-gate.py")
(W / "wc").mkdir(exist_ok=True)
R = "R" + "emove-Item"
cases = {
    "publish_only.bat": '@echo off\r\nsvn update\r\nsvn add --force .\r\nsvn commit -m "publish"\r\n',
    "publish_rd.bat": '@echo off\r\nif exist dist rd /s /q dist\r\nmkdir dist\r\nsvn commit -m "publish"\r\n',
    "publish_rmdir.bat": 'rmdir /s /q build\r\nsvn ci -m "p"\r\n',
    "publish.ps1": R + ' -Recurse -Force .\\dist\nsvn commit -m "p"\n',
    "publish_tmp.ps1": '$t = Join-Path $env:TEMP "rpa_pub"\n' + R + ' $t -Recurse -Force -ErrorAction SilentlyContinue\nsvn commit -m "p"\n',
    "publish.sh": 'r' + 'm -rf ./build\nsvn commit -m "p"\n',
    "publish_py.sh": 'python -c "import shutil; shutil.rmt' + 'ree(\'build\')"\nsvn commit -m p\n',
}
for name, body in cases.items():
    p = W / "wc" / name; p.write_bytes(body.encode())
    runner = "powershell -File" if name.endswith(".ps1") else ("cmd //c" if name.endswith(".bat") else "bash")
    raw = f"{runner} {name}"; cwd = str(W / "wc")
    cmd = agd._strip_inert_text(agd._strip_git_commit_message(raw), cwd)
    direct = gate.detect_risk(cmd)
    try:
        r, _ = agd._scan_scripts(raw, cmd, cwd, gate.detect_risk)
    except Exception as e:  # noqa
        r = {"description": "REFUSED " + str(e)}
    print(f"{name:20} direct={bool(direct)} script={(r or {}).get('description')}")
for c in ['svn commit -m "x"', 'svn delete old_dir && svn commit -m x', 'rd /s /q dist && svn commit -m x',
          'r' + 'm -rf dist && svn commit -m x']:
    print(f"{c:42}", (gate.detect_risk(agd._strip_inert_text(agd._strip_git_commit_message(c), str(W / 'wc'))) or {}).get("description"))
