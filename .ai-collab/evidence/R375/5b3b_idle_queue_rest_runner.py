# 5b3bc151 측정 잔여 단계만 실행 (12-22 측정이 stream200 뒤 메모리 강제 종료로 끊김 · idle 1800초·load 2회·큐 4종은 완료)
# 측정 함수는 .ai-collab/evidence/R375/5b3b_idle_queue_measure.py 정본을 그대로 불러 쓴다 (재구현 없음).
import importlib.util, json, os, shutil, sys, tempfile, time

ROOT = r"C:\pjt\orchestration_v1"
spec = importlib.util.spec_from_file_location("m", os.path.join(ROOT, ".ai-collab", "evidence", "R375", "5b3b_idle_queue_measure.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

out = sys.argv[1]
fo = open(out, "w", encoding="utf-8")


def emit(r):
    fo.write(json.dumps(r, ensure_ascii=False) + "\n")
    fo.flush()


real_before = m.real_state_probe()
base = tempfile.mkdtemp(prefix="idleq5b3b-rest-")
try:
    iso, head = m.make_copy(base)
    emit({"phase": "start-rest", "head": head, "real_before": real_before})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": iso, "ORCHESTRATION_ROOT": iso, "PYTHONIOENCODING": "utf-8",
           "TEMP": os.path.join(iso, "_tmp"), "TMP": os.path.join(iso, "_tmp")}
    os.environ["ORCHESTRATION_ROOT"] = iso
    sys.path.insert(0, os.path.join(iso, ".claude", "scripts", "lib"))
    import state_db as sdb  # noqa: E402 — 격리 복사본의 모듈
    m.queue_scenario(sdb, base, env, "indep200hook", 200, None, recover="hook", emit=emit)
    m.cap_scenario(sdb, base, emit)
    emit({"phase": "code_refs", **m.code_refs(iso)})
finally:
    time.sleep(2)
    for _ in range(5):
        shutil.rmtree(base, ignore_errors=True)
        if not os.path.exists(base):
            break
        time.sleep(2)
    real_after = m.real_state_probe()
    emit({"phase": "end-rest", "cleanup": "완료" if not os.path.exists(base) else "일부 남음",
          "real_after": real_after, "real_unchanged": real_after == real_before})
    fo.close()
