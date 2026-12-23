"""24c25790 잔여: 직렬 실행 session_sec 과소(pytest «in Xs» 보다 최대 119초 작음) 원인 표적 재현.
가설: pytest tmpdir 의 pytest_sessionfinish(오래된 pytest-N 폴더 정리 · keep=3)가 결과 플러그인 sessionfinish 뒤에 돈다.
직렬 = 컨트롤러가 basetemp 를 만들어 정리까지 함 · xdist = 일꾼이 정리(일꾼 종료 전 → 컨트롤러 세션 안).
사용: python -X utf8 repro.py <kit 루트> <작업 폴더>"""
import importlib.util, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

kit, work = Path(sys.argv[1]), Path(sys.argv[2])
spec = importlib.util.spec_from_file_location("iv", kit / ".claude/scripts/lib/independent_verifier.py")
iv = importlib.util.module_from_spec(spec); spec.loader.exec_module(iv)
work.mkdir(parents=True, exist_ok=True)
(work / "orch_plug.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
(work / "t").mkdir(exist_ok=True)
(work / "t" / "test_one.py").write_text("def test_a(tmp_path):\n    (tmp_path / 'x').write_text('1')\n", encoding="utf-8")


def run(case, old_dirs, files_per_dir, workers=None):
    root = work / f"root_{case}"
    shutil.rmtree(root, ignore_errors=True)
    user = root / f"pytest-of-{os.environ.get('USERNAME') or os.environ.get('USER') or 'u'}"
    user.mkdir(parents=True)
    for n in range(old_dirs):                      # 지난 세션이 남긴 numbered 폴더 (keep=3 넘는 것은 이번 세션 끝에 지워짐)
        d = user / f"pytest-{n}"
        for i in range(files_per_dir):
            sub = d / f"s{i // 200}"
            sub.mkdir(parents=True, exist_ok=True)
            (sub / f"f{i}.txt").write_bytes(b"x" * 64)
        mt = time.time() - 3600 * (old_dirs - n)
        os.utime(d, (mt, mt))
    st = work / f"status_{case}.json"
    st.unlink(missing_ok=True)
    env = dict(os.environ, PYTEST_DEBUG_TEMPROOT=str(root), ORCH_BATCH_STATUS=str(st),
               PYTHONPATH=str(work), PYTHONDONTWRITEBYTECODE="1")
    for k in ("ORCH_BATCH_OUTCOMES", "ORCH_BATCH_PLANNED", "PYTEST_CURRENT_TEST", "PYTEST_XDIST_WORKER",
              "ORCH_BATCH_OWNER_STATUS", "ORCH_BATCH_OWNER_OUTCOMES", "ORCH_BATCH_OWNER_PLANNED"):
        env.pop(k, None)
    args = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "orch_plug", "-p", "no:cacheprovider",
            "-c", os.devnull, "--rootdir", str(work / "t"), "--confcutdir", str(work / "t"), str(work / "t")]
    if workers:
        args[6:6] = ["-n", str(workers)]
    t0 = time.monotonic()
    p = subprocess.run(args, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    wall = time.monotonic() - t0
    s = json.loads(st.read_text(encoding="utf-8"))
    m = re.search(r"in ([0-9.]+)s", p.stdout)
    left = sorted(x.name for x in user.iterdir()) if user.exists() else []
    return {"case": case, "rc": p.returncode, "old_dirs": old_dirs, "files_per_dir": files_per_dir, "workers": workers,
            "pytest_in_sec": float(m.group(1)) if m else None, "session_sec": s.get("session_sec"),
            "post_sessionfinish_sec": s.get("post_sessionfinish_sec"),
            "gap_pytest_minus_session": round(float(m.group(1)) - s["session_sec"], 3) if m else None,
            "proc_wall_sec": round(wall, 3), "dirs_left": left}


res = [run("clean_serial", 0, 0),
       run("old_serial", 6, int(os.environ.get("FILES", "4000"))),
       run("old_xdist2", 6, int(os.environ.get("FILES", "4000")), workers=2)]
print(json.dumps(res, ensure_ascii=False, indent=1))
