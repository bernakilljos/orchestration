#!/usr/bin/env python3
"""세션 스냅샷 저장 — /clear 전에 또는 cycle 끝마다 자동 호출.

저장 내용:
- 현재 cycle 번호
- 미완료 task (pending 1~28)
- 마지막 5개 git commit
- 마지막 30min report 경로
- 핵심 결함 (logs 분석)
- 다음 action

위치: .claude/context-cache/session-snapshot.md
"""
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / ".claude" / "context-cache"
CACHE.mkdir(parents=True, exist_ok=True)
SNAPSHOT = CACHE / "session-snapshot.md"


def _atomic_write(path: Path, text: str) -> None:
    """2026-12-18 R375 durable: 임시 파일에 다 쓰고 fsync 뒤 os.replace — 중간에 죽어도 원본은 옛 내용 그대로 (부분 쓰기로 원본이 잘리지 않음)."""
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        # 12-25 CI(Windows 3.14) 12-24 5회 연속 실패: 두 세션이 같은 정본에 동시에 교체하면 Windows 는 PermissionError(WinError 5)
        #   → 짧게 재시도 (최대 약 1초 · C7 멈춤 방지) · 끝내 실패하면 그대로 올림 (조용히 넘기지 않음)
        for i in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if i == 9 or path.is_dir():   # 대상 자리에 폴더 = 풀리지 않는 확정 실패 (정본 request-ledger._atomic_write · ef8dbc6f 와 같은 기준)
                    raise
                time.sleep(0.02 * (i + 1))
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.check_output(cmd, cwd=ROOT, encoding="utf-8", errors="replace", timeout=15)
    except Exception as e:
        return f"(error: {e})"


def _other_status() -> str:
    """git 이 아닌 폴더의 변경 목록 (공통 정본 vcs_capability) · 모르면 모른다고 적는다."""
    import importlib.util as ilu
    try:
        spec = ilu.spec_from_file_location("_sss_vcs", ROOT / ".claude" / "scripts" / "lib" / "vcs_capability.py")
        vc = ilu.module_from_spec(spec)
        spec.loader.exec_module(vc)
        r = vc.changes(ROOT)
    except Exception as e:  # noqa: BLE001
        return f"(변경 확인 실패: {type(e).__name__})"
    if not r["known"]:
        return "(변경 확인 불가: %s)" % " · ".join(r["reasons"])
    head = "형상관리: %s%s" % (r["kind"], (" · " + " · ".join(r["reasons"])) if r["reasons"] else "")
    more = ["… 외 %d개" % (len(r["files"]) - 40)] if len(r["files"]) > 40 else []
    return "\n".join([head, *r["files"][:40], *more])


def _said_recently() -> str:
    """사용자가 한 말 최근 5개 — 고르는 규칙은 이어받기 도구(resume-last-24h.last_prompts)와 같은 것.
    01-01 실측: 작업 도중에 보낸 말은 hook-trace.log 에 남지 않아 22:08 의 두 마디가 스냅샷에서 빠졌다."""
    import importlib.util as ilu
    try:
        spec = ilu.spec_from_file_location("_sss_resume", ROOT / ".claude" / "scripts" / "resume-last-24h.py")
        rl = ilu.module_from_spec(spec)
        spec.loader.exec_module(rl)
        return "\n".join(f"- [{ts}] {' '.join(said.split())[:160]}" for said, ts in rl.last_prompts(5, rl.DB))
    except Exception:  # noqa: BLE001 — 이 칸 때문에 스냅샷 저장이 멈추면 안 된다 (빈 글이면 종전 기록을 쓴다)
        return ""


def main() -> None:
    now =datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if _run(["git", "rev-parse", "--is-inside-work-tree"]).strip() == "true":
        git_log = _run(["git", "log", "--oneline", "-10"])
        git_status = _run(["git", "status", "--short"])
    else:                                    # R375 환경 묶음: git 오류 문자열이 «변경 목록» 자리에 들어갔다
        git_log, git_status = "(git 작업본 아님)", _other_status()

    reports_dir = ROOT / ".claude" / "logs" / "30min-reports"
    last_reports = []
    if reports_dir.exists():
        files = sorted(reports_dir.glob("*.md"), reverse=True)[:3]
        last_reports = [f.name for f in files]

    pending_dir = ROOT / ".claude" / "pending"
    pending_items = []
    if pending_dir.exists():
        for f in sorted(pending_dir.glob("*.md"))[:30]:
            pending_items.append(f.name)

    # 직전 세션의 사용자 지시 — 대화 DB 에서, 없으면 hook-trace.log 에서 실측 (하드코딩 금지)
    recent_prompts = _said_recently() or "(기록 없음)"
    trace = ROOT / ".claude" / "logs" / "hook-trace.log"
    if recent_prompts == "(기록 없음)" and trace.exists():
        lines = []
        try:
            for ln in trace.read_text(encoding="utf-8", errors="replace").splitlines()[-400:]:
                if "user-prompt-auto-planner" in ln and "|" in ln:
                    ts = ln.split("]")[0].lstrip("[") if "]" in ln else ""
                    txt = ln.split("|", 1)[1].strip()
                    if txt:
                        lines.append(f"- [{ts}] {txt[:160]}")
        except Exception:
            lines = []
        if lines:
            recent_prompts = chr(10).join(lines[-5:][::-1])

    queue_dir = ROOT / ".claude" / "tasks" / "queue"
    queue_count = len(list(queue_dir.glob("*.md"))) if queue_dir.exists() else 0

    done_dir = ROOT / ".claude" / "tasks" / "done"
    done_count = len(list(done_dir.glob("*.md"))) if done_dir.exists() else 0

    content = f"""# 세션 스냅샷 — {now}

자동 저장. SessionStart hook 이 이 파일 발견하면 systemMessage 로 로드.

## 현재 상태

- 작업 디렉토리: {ROOT}
- 저장 시각: {now}

## 미완료 task (pending)

{chr(10).join(f"- {p}" for p in pending_items) if pending_items else "- (pending 없음)"}

## Codex 큐 상태

- 큐 대기: {queue_count}
- 완료 (시도): {done_count}

## 최근 30min reports

{chr(10).join(f"- .claude/logs/30min-reports/{r}" for r in last_reports) if last_reports else "- (없음)"}

## 최근 git commits

```
{git_log.strip()}
```

## Working tree

```
{git_status.strip() if git_status.strip() else "(clean)"}
```

## 직전 세션의 사용자 지시 (최근 순)

{recent_prompts}

## 이어서 할 일

위 지시와 Working tree 의 미커밋 변경이 곧 진행 중이던 작업이다.
새로 시작하지 말고 여기서 이어갈 것. 하드코딩된 할 일 목록은 두지 않는다
(2026-09-08: 3개월 전 목록이 계속 주입되던 결함 교정).
핵심 룰은 MEMORY.md 인덱스가 세션 시작 시 별도로 주입한다.
"""
    # 2026-12-23 Q06(R796): 초 단위 이름은 같은 초 두 저장(세션 2개 · Stop+주기 훅)이 앞 백업을 덮었다 (실측 5회 중 3회) →
    # 초 뒤에 마이크로초·pid 를 붙여 이름이 겹치지 않게 · 이름 정렬 = 시간 순 그대로 (옛 초 단위 이름과 섞여도 · 7개 상한 유지)
    # 12-25: 이름이 겹치지 않는 백업을 정본보다 먼저 쓴다 — 정본 교체가 동시 실행으로 실패해도 이 세션 내용은 남는다
    backup = CACHE / f"session-snapshot-{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{os.getpid()}.md"
    _atomic_write(backup, content)
    backups = sorted(CACHE.glob("session-snapshot-*.md"), reverse=True)
    for old in backups[7:]:
        try:
            old.unlink()
        except FileNotFoundError:
            pass                       # 다른 세션이 먼저 정리함 (동시 실행)

    _atomic_write(SNAPSHOT, content)
    print(f"[snapshot] saved {SNAPSHOT}")


if __name__ == "__main__":
    main()
