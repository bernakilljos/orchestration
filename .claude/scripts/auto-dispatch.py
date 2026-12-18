"""mHC 자동 인수인계 chain — Claude 결정 -> 자동 AI dispatch.

흐름:
1. classify-task.py 로 사용자 메시지 분류
2. AI 결정 (codex/gemini/haiku/claude)
3. task-instruction.md 자동 작성
4. .claude/tasks/ 또는 ~/.claude/orca/ 에 enqueue -> 워커 폴링
"""
import sys
import os
import json
import time
import re
import hashlib
from pathlib import Path
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
TASKS_DIR = PROJECT_ROOT / ".claude" / "tasks"
sys.path.insert(0, str(PROJECT_ROOT / ".claude" / "scripts"))
sys.path.insert(0, str(PROJECT_ROOT / ".claude" / "scripts" / "lib"))
import orch_names  # noqa: E402  정본 이름 맵 (물리 DB·전역 큐 이름은 여기 한 곳 · 전환 = 승인 단계 (e))

GLOBAL_QUEUE = orch_names.global_queue_root()
STATE_DB = orch_names.state_db_path(PROJECT_ROOT)
from importlib import import_module
_classify = import_module("classify-task")
classify = _classify.classify


def _register_task(task_file: str, ai: str) -> str:
    """2026-10-26 P1-1 fix: enqueue 시 orca.db.tasks INSERT (status=pending).
    워커가 pick-up 시 status=locked·completed·failed UPDATE 로 상태 전환 추적.
    실패해도 enqueue 자체는 성공 (best-effort · DB 없어도 파일 큐는 유지)."""
    try:
        import sqlite3
        if not STATE_DB.exists():
            return ""
        task_id = Path(task_file).stem  # task-20261026-141900-codex-foo
        now = int(time.time())
        with sqlite3.connect(str(STATE_DB)) as c:
            c.execute(
                "INSERT OR IGNORE INTO tasks (task_id, task_file, ai_assigned, status, created_at) "
                "VALUES (?, ?, ?, 'pending', ?)",
                (task_id, task_file, ai, now)
            )
        return task_id
    except Exception:
        return ""  # noqa: BLE001


# 2026-12-19 R375 Durable 게시 경계(30af1dd2 · dec173d3): open(x) 는 «이름 생성» 만 배타적이고 쓰는 동안 최종 task-*.md 가 이미 보여
#   워커(codex/gemini/haiku-auto.bat 의 task-*.md 검색)가 빈·부분 본문을 집을 수 있었고, 재전송·고아 조정은 이름만 보고 성공·등록했다.
#   → 소비자 패턴에 안 걸리는 임시 이름(.tmp-….partial)에 끝까지 쓰고 fsync 한 뒤 덮어쓰지 않는 링크로 최종 이름에 게시 ·
#     본문 끝 봉인 줄(본문 sha256)로 «완성본» 을 판정 · 중복·고아 등록은 완성본만 (부분·봉인 없는 해시 이름 파일은 보존만 · 소비자 쪽 기존 동작 그대로)
_SEAL_RX = re.compile(r"\n<!-- orch-task-sha256:([0-9a-f]{64}) -->\n?\Z")
_HASH_NAME_RX = re.compile(r"-h[0-9a-f]{10}(?:-chunk\d{2})?\.md\Z")


def _seal(text: str) -> str:
    return text + "\n<!-- orch-task-sha256:%s -->\n" % hashlib.sha256(text.encode("utf-8")).hexdigest()


def _task_complete(path: Path) -> bool:
    """봉인 줄이 있고 그 앞 본문의 sha256 이 일치하면 완성본 (빈 파일·쓰다 만 파일·봉인 없음·손상 = False · 읽기 실패 = False)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    m = _SEAL_RX.search(text)
    return bool(m) and hashlib.sha256(text[:m.start()].encode("utf-8")).hexdigest() == m.group(1)


def _publish(final: Path, text: str) -> bool:
    """완성본만 최종 이름에 게시 — True = 새로 게시 · False = 같은 이름이 이미 있음(기존 파일 불변).
    임시 파일 = 같은 폴더(같은 파일시스템) · 소비자 패턴 task-*.md 와 겹치지 않는 이름 · 쓰기 실패 시 자기 임시 파일만 지우고 예외 전달."""
    import secrets
    tmp = final.with_name(".tmp-%s.%d.%s.partial" % (final.name, os.getpid(), secrets.token_hex(4)))
    try:
        with open(tmp, "x", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    try:
        os.link(tmp, final)                     # 대상이 있으면 FileExistsError (Windows·POSIX 공통 · 덮어쓰기 없음)
    except FileExistsError:
        tmp.unlink()
        return False
    except OSError:
        if os.name != "nt":                     # POSIX rename 은 덮어쓰므로 대체 경로로 쓰지 않는다 (임시 파일은 보존 · 다음 호출이 재시도)
            raise
        try:
            os.rename(tmp, final)               # Windows rename = 대상이 있으면 실패 (덮어쓰기 없음)
        except FileExistsError:
            tmp.unlink()
            return False
        return True
    tmp.unlink()
    return True


def reconcile_queue(queue_dir: Path) -> dict:
    """2026-12-18 R375 파일 성공·DB 실패 조정 (재시작·enqueue 때 멱등).
    - 파일만 있는 고아 (큐 파일 O · tasks 행 X): 그 파일 이름의 추적 ID 로 pending 등록 (INSERT OR IGNORE)
    - DB 만 있는 고아 (pending 행 O · 파일 X · 5분 지난 것): 실행할 파일이 없으므로 failed 로 닫음 (completed 아님)
    DB 가 없으면 아무것도 안 함 (파일 큐 단독 동작 유지). 같은 큐 폴더 밑 파일만 대상."""
    out = {"registered": [], "closed": []}
    try:
        import sqlite3
        if not STATE_DB.exists() or not Path(queue_dir).exists():
            return out
        qd = str(Path(queue_dir))
        with sqlite3.connect(str(STATE_DB)) as c:
            known = {r[0] for r in c.execute("SELECT task_id FROM tasks")}
            for f in sorted(Path(queue_dir).glob("task-*.md")):
                if f.stem in known:
                    continue
                if _HASH_NAME_RX.search(f.name) and not _task_complete(f):
                    out.setdefault("incomplete", []).append(f.stem)   # 30af1dd2: 부분·손상 = pending 정상 등록 X (원본 보존)
                    continue
                m = re.match(r"task-\d{8}-\d{6}-([a-z]+)-", f.name)
                if _register_task(str(f), m.group(1) if m else ""):
                    out["registered"].append(f.stem)
            now = int(time.time())
            for tid, tf in c.execute(
                "SELECT task_id, task_file FROM tasks WHERE status='pending' AND created_at < ?", (now - 300,)
            ).fetchall():
                if tf and str(Path(tf).parent) == qd and not Path(tf).exists():
                    c.execute("UPDATE tasks SET status='failed', completed_at=? WHERE task_id=? AND status='pending'", (now, tid))
                    out["closed"].append(tid)
    except Exception:  # noqa: BLE001 — best-effort
        pass
    return out


def _evidence_rule() -> str:
    """사실 표기 규칙 — 수정 Agent·Judge 와 같은 정본 (independent_verifier.FACT_TAG_RULE) 을 그대로 쓴다."""
    try:
        sys.path.insert(0, str(PROJECT_ROOT / ".claude" / "scripts" / "lib"))
        from independent_verifier import FACT_TAG_RULE
        return FACT_TAG_RULE
    except Exception as e:  # noqa: BLE001 — 규칙을 못 읽어도 작업 지시서는 만든다 (사실대로 표기)
        return f"[미확인] 사실 표기 규칙을 읽지 못함: {type(e).__name__}"


def make_task_instruction(message: str, ai: str, task_type: str, reason: str, chunk_info: str = "") -> str:
    """task-instruction.md 자동 작성."""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # AI 별 context 한계 (Codex 작아 chunk 필요)
    AI_CONTEXT = {"codex": "128k", "haiku": "200k", "gemini": "1M+", "claude": "1M"}
    ctx_limit = AI_CONTEXT.get(ai, "unknown")
    return f"""# Task — Auto-Dispatched

**Timestamp**: {ts}
**Assigned AI**: {ai} (context limit: {ctx_limit})
**Task Type**: {task_type}
**Reason**: {reason}
{chunk_info}

## Original Request

{message}

## Expected Output

- {ai} 가 위 요청 분석 + 실행
- 완료 시 결과 파일 또는 commit
- 검증: verify-* 도구 자동 발동

## 완료 증명 (근거가 없으면 완료 아님 · execution-contract.md § 5)

{_evidence_rule()}

결과 보고에 아래 7개를 모두 적는다. 확인하지 못한 항목은 [미확인] 으로 남긴다.
1. 요구사항: 무엇을 해결해야 하는가
2. 구현 근거: 파일:줄
3. 실행 증거: 실제로 실행한 명령·테스트와 종료 코드 (Mock 실행이면 Mock 이라고 적는다)
4. 회귀 검증: 관련 기존 테스트 결과
5. 외부 근거: 외부 API·라이브러리에 의존하면 공식 문서 URL·버전·확인 날짜 (본문을 읽은 것만)
6. 실패 분석: 남은 오류와 재현 조건
7. 최종 판정: PASS / PARTIAL / BLOCKED / FAIL

## Auto-Dispatch Metadata

```json
{json.dumps({"ai": ai, "task_type": task_type, "reason": reason, "context_limit": ctx_limit, "auto": True}, ensure_ascii=False)}
```
"""


def estimate_tokens(text: str) -> int:
    """대략적 토큰 추정 (한글-영어 혼합 평균)."""
    # 한글 1자 ≈ 1.5 token, 영어 4자 ≈ 1 token 추정
    return int(len(text) * 1.2)


def chunk_message(message: str, chunk_size_tokens: int = 50000) -> list:
    """큰 task 자동 chunk 분할 (Codex 용).

    파일-섹션 단위 우선 분할. 안 되면 줄 단위.
    """
    estimated = estimate_tokens(message)
    if estimated <= chunk_size_tokens:
        return [message]
    # 줄 단위 분할 (chunk_size_tokens 까지)
    lines = message.split("\n")
    chunks = []
    current = []
    current_tokens = 0
    for line in lines:
        line_tokens = estimate_tokens(line)
        if current_tokens + line_tokens > chunk_size_tokens and current:
            chunks.append("\n".join(current))
            current = [line]
            current_tokens = line_tokens
        else:
            current.append(line)
            current_tokens += line_tokens
    if current:
        chunks.append("\n".join(current))
    return chunks


def enqueue(message: str, target: str = "local") -> dict:
    """task 자동 분류 + dispatch + Codex chunk 분할."""
    result = classify(message)
    ai = result["ai"]
    if ai == "claude":
        return {**result, "dispatched": False, "reason": result["reason"] + " — Claude 직접 처리"}

    # AI 별 chunk_size — Codex 작아서 자동 분할
    CHUNK_SIZE = {"codex": 50000, "haiku": 150000, "gemini": 500000}
    chunk_limit = CHUNK_SIZE.get(ai, 100000)
    chunks = chunk_message(message, chunk_limit)
    queue_dir = GLOBAL_QUEUE if target == "global" else TASKS_DIR
    queue_dir.mkdir(parents=True, exist_ok=True)
    reconcile_queue(queue_dir)   # 이전 호출에서 파일만 남은 고아·DB 만 남은 고아를 먼저 맞춤

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_msg = re.sub(r"[^\w\-]", "_", message[:30])
    task_files = []
    task_ids = []
    duplicates = 0
    for i, chunk in enumerate(chunks, 1):
        chunk_info = f"\n**Chunk**: {i}/{len(chunks)} (자동 분할 — {ai} context 한계 대응)" if len(chunks) > 1 else ""
        instruction = make_task_instruction(chunk, ai, result["task_type"], result["reason"], chunk_info)
        suffix = f"-chunk{i:02d}" if len(chunks) > 1 else ""
        # 2026-12-18 R375: 파일명 = 초 단위 시각 + 앞 30자 만으론 같은 초·같은 머리말의 다른 요청이 같은 경로 → 덮어쓰기.
        #   본문 해시(AI + chunk 본문)를 이름에 넣어 구분 · 같은 본문이 큐에 이미 있으면 새로 만들지 않고 그 파일을 돌려줌 ·
        #   생성은 'x' 모드(원자적 · 이미 있으면 실패) — 어떤 경우에도 기존 파일을 덮어쓰지 않는다.
        bh = hashlib.sha256(f"{ai}\n{chunk}".encode("utf-8", "replace")).hexdigest()[:10]
        # 30af1dd2: 같은 요청이 큐에 «완성본» 으로 있을 때만 중복 (이름만 같은 빈·부분 파일은 성공으로 세지 않음 · 그 파일은 건드리지 않음)
        pending = [f for f in sorted(queue_dir.glob(f"task-*-{ai}-*-h{bh}{suffix}.md")) if _task_complete(f)]
        if pending:
            task_files.append(str(pending[0]))
            duplicates += 1
            tid = _register_task(str(pending[0]), ai)   # 파일만 남은 고아 재전송 시 등록 (INSERT OR IGNORE · 멱등)
            if tid:
                task_ids.append(tid)
            continue
        sealed = _seal(instruction)
        task_file, published = None, False
        for n_try in range(6):                    # 같은 이름의 부분 파일이 남아 있으면 덮어쓰지 않고 다른 이름으로 (_r1.. · 해시 꼬리 유지)
            cand = queue_dir / f"task-{ts}-{ai}-{safe_msg}{'_r%d' % n_try if n_try else ''}-h{bh}{suffix}.md"
            if _publish(cand, sealed):
                task_file, published = cand, True
                break
            if _task_complete(cand):              # 동시 호출이 같은 요청을 먼저 완성 게시 = 그 파일을 그대로 씀
                task_file = cand
                break
        if task_file is None:
            raise RuntimeError(f"task 게시 실패 — 같은 이름의 미완성 파일이 계속 남음: {queue_dir}")
        task_files.append(str(task_file))
        if not published:
            duplicates += 1
            tid = _register_task(str(task_file), ai)
            if tid:
                task_ids.append(tid)
            continue
        # 2026-10-26 P1-1: orca.db.tasks INSERT (status=pending · 워커가 pick-up 시 UPDATE)
        tid = _register_task(str(task_file), ai)
        if tid:
            task_ids.append(tid)

    return {
        **result,
        "dispatched": True,
        "duplicate": duplicates == len(chunks),
        "task_files": task_files,
        "task_ids": task_ids,
        "chunks": len(chunks),
        "target": target,
        "worker": f"{ai}-auto",
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        if not sys.stdin.isatty():
            msg = sys.stdin.read().strip()
        else:
            print("usage: auto-dispatch.py '<사용자 메시지>' [--global]")
            sys.exit(2)
    else:
        msg = sys.argv[1] if not sys.argv[1].startswith("--") else " ".join(sys.argv[2:])

    target = "global" if "--global" in sys.argv else "local"
    if "--reconcile" in sys.argv:
        print(json.dumps(reconcile_queue(GLOBAL_QUEUE if target == "global" else TASKS_DIR), ensure_ascii=False))
        sys.exit(0)
    res = enqueue(msg, target)
    print(json.dumps(res, ensure_ascii=False, indent=2))
