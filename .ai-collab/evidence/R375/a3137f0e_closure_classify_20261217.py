"""a3137f0e 종결 자료 생성기 (읽기 전용 · 2026-12-17).

입력(재사용): a3137f0e_ext_ledger_20261215.json(578지점) · a3137f0e_static_reach_20261217.json(파일별 정적 경로).
코드 본문은 고정 커밋(BASE)의 blob 을 `git show` 로 읽는다 — 작업본이 바뀌어도 결과가 같다.

1) 정적 경로가 없는 179지점: 사람이 코드 문맥(해당 줄 앞뒤)을 열어 본 판정을 아래 표(FILES·NONEXEC·NOTE)에 적어 두고,
   이 스크립트는 그 판정을 원장 행과 맞추고 «그 줄에 대상 이름이 실제로 있는지» 를 다시 확인한다 (없으면 미확인으로 내림).
2) 시험 없는 237지점: 해당 줄과 그 함수 본문에서 영향(읽기/변경)·보호(예외 처리·존재 확인)·실행 노출을 뽑아 위험 등급을 붙인다.
   판단 근거가 코드에서 안 나오면 «미확인».

실행: python a3137f0e_closure_classify_20261217.py [출력.md]   (출력 생략 = 집계만 표준 출력)
한계: 정적 분석이다. 그 줄이 운영에서 실제로 실행됐다는 증명이 아니다.
"""
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "6f8a34475bb71fdbe4877fcf6e8e04fc6d4c65b6"
sys.path.insert(0, str(HERE))
from a3137f0e_env_ledger_20261217 import classify_row  # noqa: E402

H, N, U = "해당", "비해당", "미확인"
S = ".claude/scripts/"

# 파일별 실행 방식 (사람이 호출 지점을 열어 확인 · 근거 = 파일:행) — (기본 판정, 실행 방식, 근거, 노출)
#   노출: auto = 사람 확인 없이 돈다(훅·예약·감시기) · manual = 사람이 직접 실행 · none = 실행 경로를 못 찾음
FILES = {
    ".claude/hooks/lookup-history.sh": (U, "대체된 훅", "retired-hooks.json:14 에 퇴역 등록 · settings.json 등록 없음 · 단 prompt-hooks-presets.json:53 에 실행 명령이 남아 있고 switch-prompt-hooks.py 가 그 프리셋을 적용할 수 있음", "none"),
    ".claude/hooks/suggest-skills.sh": (N, "대체된 훅", "retired-hooks.json:17 · prompt-hooks-presets.json:74 잔존", "none"),
    S + "adaptive-audit.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt 사용 안내", "manual"),
    S + "adaptive-measure.py": (H, "사람이 직접 실행 + 다른 도구가 하위 프로세스로 실행", "adaptive-audit.py:175", "manual"),
    S + "adaptive-schema-migrate.py": (H, "사람이 직접 실행", "메인 가드 · adaptive-audit.py:315 실행 안내 문자열", "manual"),
    S + "audit-15-axes.py": (U, "실행 경로 못 찾음", "코드·명령 문서·안내 문서 참조 0 (고아 후보)", "none"),
    S + "build-arch-lecture-doc.py": (N, "사람이 직접 실행(문서 생성)", "지점 전부가 강의 본문 문자열", "manual"),
    S + "claude-auto.bat": (H, "감시기가 이름으로 실행(워커)", "lib/watchdog_helpers.py:103 · 워커는 기본 꺼짐", "auto"),
    S + "cleanup-on-demand.sh": (H, "명령 문서의 처리기", "plugins/exec_orch/commands/cleanup.md:32", "manual"),
    S + "codex-auto-global.bat": (H, "사람이 직접 실행(워커)", ".claude/skills/exec_orca-auto.md 사용 안내 · 코드에서 시작하는 곳 없음", "manual"),
    S + "codex-auto.bat": (H, "감시기가 이름으로 실행(워커)", "lib/watchdog_helpers.py:100 · 워커는 기본 꺼짐", "auto"),
    S + "deploy.bat": (H, "사람이 직접 실행", "plugins/*/hooks/hook-06-notify.md 사용 안내", "manual"),
    S + "design.bat": (U, "실행 경로 못 찾음", "코드·명령 문서·안내 문서 참조 0", "none"),
    S + "expire-stale.py": (U, "실행 경로 못 찾음", "메인 가드는 있으나 코드·명령 문서·안내 문서 참조 0", "none"),
    S + "external-trends-sync.sh": (H, "예약 작업 래퍼가 실행", "external-trends-sync.bat:32 · 이 PC 예약 등록 여부는 저장소 밖", "auto"),
    S + "external-watchdog-unregister.bat": (H, "사람이 직접 실행", "external-watchdog-register.bat:63 해제 안내", "manual"),
    S + "final-verification.py": (U, "실행 경로 못 찾음", "메인 가드는 있으나 코드·명령 문서·안내 문서 참조 0", "none"),
    S + "gemini-auto-global.bat": (H, "사람이 직접 실행(워커)", ".claude/skills/exec_orca-auto.md 사용 안내 · 코드에서 시작하는 곳 없음", "manual"),
    S + "gemini-auto.bat": (H, "감시기가 이름으로 실행(워커)", "lib/watchdog_helpers.py:101 · 워커는 기본 꺼짐", "auto"),
    S + "hook-profile.py": (H, "사람이 직접 실행", "메인 가드 · .claude/rules/auto-optimization.md 사용 안내", "manual"),
    S + "hourglass-audit.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "hourly-report.sh": (H, "예약 작업 래퍼가 실행", "hourly-report.bat:36 · 이 PC 예약 등록 여부는 저장소 밖", "auto"),
    S + "inject-experience.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt (훅은 이식본 hooks/prompt/inject_experience.py 를 씀)", "manual"),
    S + "inject-lecturer-intros.py": (N, "실행 경로 못 찾음", "지점 전부가 강의 본문 문자열 · 참조 0", "none"),
    S + "install-tools.sh": (H, "사람이 직접 실행", "guide.txt 사용 안내", "manual"),
    S + "integrated-audit.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "kit-stats.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "learn-style.py": (H, "사람이 직접 실행(주 1회 예약은 «예정»)", "CLAUDE.md § 3.1 · 메인 가드", "manual"),
    S + "learn-user-patterns.py": (H, "사람이 직접 실행", "plugins/exec_orch/commands/walkthrough.md:36 · 메인 가드", "manual"),
    S + "lib/broker.py": (H, "사람이 직접 실행 + 별도 계정 사본", "docstring 사용법(19~21행) · broker-setup.ps1:53 이 사본 배치", "manual"),
    S + "lib/platform_api.py": (H, "사람이 직접 실행", "메인 가드(166행 사용법) · guide.txt", "manual"),
    S + "lib/watchdog_helpers.py": (H, "감시기가 불러 씀", "watchdog.py:33 import", "auto"),
    S + "mark-applied.py": (H, "사람이 직접 실행", "hooks/prompt/inject_experience.py:168 실행 안내 · guide.txt", "manual"),
    S + "memory-candidate.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "migrate-approval-gate.py": (H, "사람이 직접 실행", ".claude/rules/approval-gate-rules.md 마이그레이션 안내", "manual"),
    S + "monitor.bat": (H, "사람이 직접 실행", "plugins/*/hooks/hook-06-notify.md 사용 안내", "manual"),
    S + "nightly-optimize.py": (H, "예약 작업 래퍼가 실행", "nightly-optimize.bat:33 · 이 PC 예약 등록 여부는 저장소 밖", "auto"),
    S + "notify.bat": (H, "사람이 직접 실행", "plugins/*/hooks/hook-06-notify.md 사용 안내", "manual"),
    S + "orca-10min-loop.bat": (H, "예약 작업으로 등록되는 래퍼", "setup/modules/19-orca-10min-loop.bat:19", "auto"),
    S + "promote-experience.py": (U, "실행 경로 못 찾음", "메인 가드는 있으나 코드·명령 문서·안내 문서 참조 0", "none"),
    S + "promote-solutions.py": (U, "실행 경로 못 찾음", "메인 가드는 있으나 코드·명령 문서·안내 문서 참조 0", "none"),
    S + "quality-baseline.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "rag-graph.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "rag-multimodal.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "render-motion.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    S + "smoke-test-screen.sh": (H, "훅이 실제로 띄움", ".claude/hooks/tool/post_edit_bg.py:81 (_detach) · tool-dispatch.py:97 등록 — 12-17 정적 분석이 놓친 연결", "auto"),
    S + "stage1-agent-isolation-check.ps1": (H, "사람이 직접 실행", "guide.txt 사용 안내", "manual"),
    S + "watchdog-start.bat": (H, "훅이 다시 띄움", "plugins/exec_orch/hooks/force-restart-stale-watchdog.sh:62 · settings.json:127 등록", "auto"),
    S + "web-cli-auto-bridge.py": (U, "실행 경로 못 찾음", "메인 가드는 있으나 코드·명령 문서·안내 문서 참조 0", "none"),
    S + "workflow-test-repair.py": (H, "사람이 직접 실행", "메인 가드 · guide.txt", "manual"),
    "plugins/design_ppt/hooks/hook-09-ocr-verify.sh": (H, "훅이 같은 내용의 사본을 띄움", ".claude/hooks/tool/hook_09_ocr_verify.py:22 (Spawn) · tool-dispatch.py:86 · 원본과 사본 내용 같음(12-17 해시 대조)", "auto"),
    "plugins/design_video/scripts/check-ffmpeg.sh": (U, "실행 경로 못 찾음", "코드·명령 문서·안내 문서 참조 0", "none"),
    "plugins/exec_orch/hooks/hook-05-post-deploy.sh": (N, "대체된 훅", "retired-hooks.json:124·139 퇴역 · settings 등록·.claude/hooks 사본·프리셋 모두 없음 (사람이 직접 실행할 가능성은 배제 못 함)", "none"),
    "plugins/exec_remote/scripts/bootstrap-vps.sh": (H, "명령 문서 절차(원격 서버에서 실행)", "plugins/exec_remote/commands/deploy.md:20", "manual"),
    "plugins/exec_scheduler/scripts/register-task.sh": (U, "실행 경로 못 찾음", "코드·명령 문서·안내 문서 참조 0", "none"),
    "plugins/mcp_social/scripts/check-mcp.sh": (U, "실행 경로 못 찾음", "코드·명령 문서·안내 문서 참조 0", "none"),
    "plugins/music_studio/scripts/check-tools.sh": (U, "실행 경로 못 찾음", "코드·명령 문서·안내 문서 참조 0", "none"),
    "setup/modules/10-video-restore.bat": (U, "실행 경로 못 찾음", "setup.bat 이 호출하지 않음 · 안내 문서 0", "none"),
    "setup/modules/18-daily-artifact-refresh.bat": (H, "사람이 직접 실행(설치 모듈)", "CLAUDE.md § 3.7 Install 안내 · setup.bat 은 호출하지 않음", "manual"),
    "setup/modules/19-orca-10min-loop.bat": (H, "사람이 직접 실행(설치 모듈)", "guide.txt:622 · setup.bat 은 호출하지 않음", "manual"),
    "setup/modules/19-webtech-sync.bat": (U, "실행 경로 못 찾음", "setup.bat 이 호출하지 않음 · 사용 안내 문서 0", "none"),
    "setup/scripts/auto-dev-wrapper.bat": (H, "예약 작업으로 등록되는 래퍼", "setup/modules/15-auto-dev.bat:30~51 (복사 후 등록)", "auto"),
}

# 외부 대상을 부르지 않는 줄 (사람이 줄을 열어 확인) — (파일, 원장 행): 이유
NONEXEC = {
    (".claude/hooks/suggest-skills.sh", 70): "안내 문구 문자열",
    (S + "adaptive-measure.py", 43): "오류 문구 문자열",
    (S + "adaptive-schema-migrate.py", 47): "오류 출력문",
    (S + "audit-15-axes.py", 144): "제목 출력문",
    (S + "cleanup-on-demand.sh", 31): "지우지 않을 목록의 값 (DB 를 열지 않음)",
    (S + "final-verification.py", 170): "근거 설명 문자열",
    (S + "hook-profile.py", 43): "경고 로그 문구",
    (S + "hook-profile.py", 72): "경고 로그 문구",
    (S + "hourglass-audit.py", 182): "결과 문구 문자열",
    (S + "install-tools.sh", 17): "Python 패키지 이름 목록 (playwright 명령을 부르지 않음 · 실제 동작은 18행)",
    (S + "integrated-audit.py", 542): "보고서 문구",
    (S + "kit-stats.py", 86): "제목 출력",
    (S + "kit-stats.py", 93): "표 이름 문자열",
    (S + "learn-user-patterns.py", 54): "경고 출력문",
    (S + "learn-user-patterns.py", 80): "결과 설명 문자열",
    (S + "memory-candidate.py", 49): "docstring",
    (S + "memory-candidate.py", 94): "오류 문구 문자열",
    (S + "orca-10min-loop.bat", 54): "진행 안내 echo",
    (S + "quality-baseline.py", 335): "한계 설명 문자열",
    (S + "rag-graph.py", 55): "docstring",
    # 아래는 237 지점에만 있는 줄
    (".claude/hooks/tool/protect_critical_files.py", 25): "보호 대상 이름 목록 (DB 를 열지 않음)",
    (S + "aggregate-rule-adherence.py", 50): "주석",
    (S + "aggregate-rule-adherence.py", 78): "출처 표시 문자열",
    (S + "aggregate-rule-adherence.py", 85): "출처 표시 문자열",
    (S + "cost-dashboard.py", 18): "오류 문구 문자열",
    (S + "lib/ledger_goal_integrity.py", 48): "오류 문구 문자열",
    ("setup/modules/13-init-state-db.bat", 29): "진행 안내 echo",
    ("plugins/exec_remote/scripts/deploy-kit.sh", 53): "화면에 보여 주는 안내문 안의 예시 명령",
}
for _f in (S + "build-arch-lecture-doc.py", S + "inject-lecturer-intros.py"):
    NONEXEC[(_f, None)] = "강의 본문 문자열"

# 해당으로 보되 덧붙일 사실
NOTE = {
    (S + "gemini-auto.bat", 66): "원장 대상 표기는 claude 지만 실제로는 claude-auto 배치가 PATH 에 있는지 확인",
    (S + "hourglass-audit.py", 178): "파일이 있는지만 확인 (DB 를 열지 않음)",
    (S + "integrated-audit.py", 349): "다른 폴더의 고정 절대 경로 아래 백업 파일 존재 확인 (344·355행에 경로 하드코딩)",
    (S + "render-motion.py", 30): "함수 정의 줄 · 다음 줄에서 PATH 검색",
    (S + "install-tools.sh", 38): "반복 목록 · 39행에서 존재 확인",
    (S + "stage1-agent-isolation-check.ps1", 122): "DB 파일을 원시 바이트로 읽음",
    (S + "stage1-agent-isolation-check.ps1", 123): "DB 파일을 원시 바이트로 읽음",
    (S + "stage1-agent-isolation-check.ps1", 125): "쓰기가 거부되는지 보는 시험 대상 경로",
    (S + "nightly-optimize.py", 56): "백업용 임시 파일에 연결",
}

# 원장 행 번호가 밀린 곳 (BASE 판에서 사람이 다시 찾음)
REMAP = {
    (S + "lib/watchdog_helpers.py", 204): 217,
    (S + "lib/watchdog_helpers.py", 327): 341,
    ("setup/modules/19-orca-10min-loop.bat", 35): 36,
    ("setup/modules/19-orca-10min-loop.bat", 39): 40,
    ("setup/scripts/auto-dev-wrapper.bat", 33): 48,
}

# 정규식으로 못 가르는 줄을 사람이 열어 보고 정한 영향 — (파일, 원장 행): (크기, 설명)
MANUAL_KIND = {
    (S + "install-tools.sh", 38): ("small", "설치 여부 확인(반복 목록 · 39행에서 확인)"),
}

_blob = {}


def blob(f):
    if f not in _blob:
        r = subprocess.run(["git", "show", "%s:%s" % (BASE, f)], cwd=ROOT, capture_output=True)
        _blob[f] = r.stdout.decode("utf-8", "replace").split("\n") if r.returncode == 0 else None
    return _blob[f]


def locate(r):
    """(현재 행, 줄 본문) — 대상 이름이 그 줄에 없으면 (None, '')."""
    f, t = r["file"], str(r.get("target", "")).lower()
    L = blob(f)
    if L is None:
        return None, ""
    ln = REMAP.get((f, r["line"]), r["line"])
    if 0 < ln <= len(L) and t in L[ln - 1].lower():
        return ln, L[ln - 1]
    return None, ""


def nonexec_reason(r):
    return NONEXEC.get((r["file"], r["line"])) or NONEXEC.get((r["file"], None))


# ── 237지점 위험 등급 ─────────────────────────────────────────────────────
W_SQL = re.compile(r"\b(INSERT|UPDATE|DELETE|CREATE\s+(TABLE|INDEX)|ALTER|DROP|VACUUM|REPLACE\s+INTO)\b|\.backup\(|ensure_\w+\(|BEGIN IMMEDIATE")
R_SQL = re.compile(r"\b(SELECT|PRAGMA)\b")
GUARD = re.compile(r"\btry:|\bexcept\b|\|\||2>\s*/dev/null|2>nul|>nul 2>&1|errorlevel|command -v|\bwhere\s+\w+\s*>nul|if exist|\[ -[fn] |\.exists\(|timeout=|--max-time|ErrorAction|\*> \$null", re.I)
BIG = [
    (re.compile(r"curl[^|\n]*\|\s*(sudo\s+\S*\s*)?(bash|sh)\b"), "내려받은 스크립트를 바로 실행"),
    (re.compile(r"\btaskkill\b", re.I), "프로세스 강제 종료"),
    (re.compile(r"\bschtasks(\.exe)?\s+/(create|delete)", re.I), "예약 작업 등록·삭제"),
    (re.compile(r"\breg\s+add\b", re.I), "레지스트리 자동 시작 등록"),
    (re.compile(r"\b(winget|pip|npm)\s+install\b|\bnpm\s+run\s+build\b", re.I), "프로그램·패키지 설치/빌드"),
    (re.compile(r"\bgh\s+pr\s+create\b"), "원격 저장소에 게시"),
    (re.compile(r"curl[^\n]*-X\s+POST", re.I), "외부 주소로 전송"),
    (re.compile(r"\bclaude\s+(mcp\s+(add|remove)|plugin\s+install)\b"), "AI 도구 설정 변경"),
    (re.compile(r"\b(claude\s+(-p|--print|--dangerously-skip-permissions)|codex\s+exec|gemini\s+(-p|--yolo))"), "AI 도구 실행(사용량 소모)"),
]
SMALL = [
    (re.compile(r"command -v|\bwhere\s|\bwhich\(|-v\s*$|--version|-version|Get-Command", re.I), "설치 여부·버전 확인"),
    (re.compile(r"\btasklist\b|schtasks\s+/query|\bwmic\b|mcp list|auth status", re.I), "상태 조회"),
    (re.compile(r"\bcurl\b"), "외부 주소 조회·내려받기"),
    (re.compile(r"\bsqlite3\s+\"?\$"), "DB 조회(명령줄)"),
    (re.compile(r"^\s*(from\s+\w+[\w.]*\s+import|import\s+\w+)"), "패키지 불러오기"),
]


def func_body(L, i):
    ind = len(L[i]) - len(L[i].lstrip())
    a = i
    while a > 0 and not (L[a].lstrip().startswith("def ") and len(L[a]) - len(L[a].lstrip()) < max(ind, 1)):
        a -= 1
    if not L[a].lstrip().startswith("def "):
        return "\n".join(L[max(0, i - 3):i + 30])
    d = len(L[a]) - len(L[a].lstrip())
    b = i + 1          # 여러 줄 함수 머리(닫는 괄호가 같은 들여쓰기)에서 끊기지 않게 해당 줄 다음부터
    while b < len(L) and (not L[b].strip() or len(L[b]) - len(L[b].lstrip()) > d):
        b += 1
    return "\n".join(L[i:b])


def exposure(r, sr):
    f = r["file"]
    if f in FILES:
        return FILES[f][3], FILES[f][1]
    cr = r.get("caller_resolved") or {}
    if cr.get("proven"):
        return "auto", str(cr.get("class"))
    if classify_row(r) == "direct_entry_proven":
        return "auto", "기존 직접 진입"
    if (sr.get(f) or {}).get("status") == "정적 실행 경로 확인":
        return "auto", "정적 실행 경로 확인(12-17)"
    return "none", "실행 경로 못 찾음"


def grade(r, sr):
    """(등급, 영향, 보호, 노출 설명, 근거)"""
    exp, expd = exposure(r, sr)
    why = nonexec_reason(r)
    if why:
        return "낮음", "실행 안 되는 줄", "-", expd, why
    ln, text = locate(r)
    if ln is None:
        return U, "-", "-", expd, "원장 행에 대상 이름이 없음(줄 이동) — 다시 찾지 못함"
    L = blob(r["file"])
    s = text.strip()
    if re.match(r"(#|rem\b|REM\b|::|echo\s(?!.*\$\()|print\(|logger\.|\"\"\")", s) and "$(" not in s:
        return "낮음", "실행 안 되는 줄", "-", expd, "주석·출력문"
    guarded = bool(GUARD.search("\n".join(L[max(0, ln - 4):ln + 3])))
    cls, tgt = r.get("class"), str(r.get("target"))
    impact, kind = None, None
    if cls == "db":
        if "connect" in tgt:
            body = func_body(L, ln - 1)
            if "mode=ro" in text:
                impact, kind = "small", "DB 읽기 전용 연결"
            elif W_SQL.search(body):
                impact, kind = "big", "DB 쓰기(연결 뒤 같은 함수에서 변경 문 실행)"
            elif R_SQL.search(body):
                impact, kind = "small", "DB 조회"
        else:
            return "낮음", "DB 파일 경로 정의·존재 확인", "-", expd, "%d행: 경로만 정함 — 실제 접근 위험은 연결 줄에서 평가" % ln
    if (r["file"], r["line"]) in MANUAL_KIND:
        impact, kind = MANUAL_KIND[(r["file"], r["line"])]
    if impact is None:
        for rx, k in BIG:
            if rx.search(text):
                impact, kind = "big", k
                break
    if impact is None:
        for rx, k in SMALL:
            if rx.search(text):
                impact, kind = "small", k
                break
    if impact is None:
        return U, "-", "보호 있음" if guarded else "보호 없음", expd, "이 줄만으로 읽기·변경을 가를 수 없음"
    g = "보호 있음" if guarded else "보호 없음"
    if impact == "big":
        lvl = "높음" if (not guarded or exp == "auto") else "중간"
    else:
        lvl = "중간" if (not guarded and exp == "auto") else "낮음"
    return lvl, kind, g, expd, "%d행: %s · %s · %s" % (ln, kind, g, "사람 확인 없이 실행" if exp == "auto" else "사람이 직접 실행" if exp == "manual" else "실행 경로 못 찾음")


def main():
    rows = json.loads((HERE / "a3137f0e_ext_ledger_20261215.json").read_text(encoding="utf-8"))["rows"]
    sr = json.loads((HERE / "a3137f0e_static_reach_20261217.json").read_text(encoding="utf-8"))["files"]
    nopath = {f for f, v in sr.items() if v["status"].startswith("경로 없음")}
    sel = sorted((r for r in rows if r["file"] in nopath and classify_row(r) not in ("invocation_proven", "direct_entry_proven")),
                 key=lambda r: (r["file"], r["line"], str(r.get("target"))))
    missing = sorted({r["file"] for r in sel} - set(FILES))
    assert not missing, missing
    out, cnt, per = [], Counter(), {}
    for r in sel:
        f = r["file"]
        base, mode, ev, _ = FILES[f]
        why = nonexec_reason(r)
        ln, _text = locate(r)
        if why:
            v, reason = N, why
        elif ln is None:
            v, reason = U, "원장 행에 대상 이름이 없음(줄 이동) — 다시 찾지 못함"
        elif base == H:
            v, reason = H, "실행 코드에서 대상을 부르거나 그 경로를 정함" + ((" · " + NOTE[(f, r["line"])]) if (f, r["line"]) in NOTE else "")
        elif base == N:
            v, reason = N, "대체돼 실행되지 않는 훅의 줄"
        elif mode == "대체된 훅":
            v, reason = U, "줄은 실행 코드 · 퇴역 목록에 있으나 프리셋에 실행 명령이 남아 있어 다시 켜질 수 있음"
        else:
            v, reason = U, "줄은 실행 코드지만 이 파일을 실행하는 경로를 찾지 못함"
        cnt[v] += 1
        per.setdefault(f, Counter())[v] += 1
        out.append((f, r["line"], ln, r.get("class"), r.get("target"), v, reason))
    un = sorted((r for r in rows if r.get("verify_id") == ["시험 없음"]), key=lambda r: (r["file"], r["line"], str(r.get("target"))))
    graded = [(r, grade(r, sr)) for r in un]
    gc = Counter(g[0] for _, g in graded)
    print("179지점:", len(sel), "파일", len({r["file"] for r in sel}), dict(cnt))
    print("237지점:", len(un), dict(gc))
    if len(sys.argv) < 2:
        return
    A = []
    A.append("## 부록 A. 정적 경로가 없던 %d지점 (%d파일) — 줄 단위 판정\n" % (len(sel), len(per)))
    A.append("| 파일 | 실행 방식 | 근거(파일:행) | 해당 | 비해당 | 미확인 |\n|---|---|---|---:|---:|---:|")
    for f in sorted(per):
        A.append("| `%s` | %s | %s | %d | %d | %d |" % (f, FILES[f][1], FILES[f][2], per[f][H], per[f][N], per[f][U]))
    A.append("\n| 파일 | 원장 행 | 지금 행 | 종류 | 대상 | 판정 | 이유 |\n|---|---:|---:|---|---|---|---|")
    for f, l0, ln, c, t, v, why in out:
        A.append("| `%s` | %d | %s | %s | %s | %s | %s |" % (f, l0, ln if ln else "-", c, t, v, why))
    A.append("\n## 부록 B. 시험 없는 %d지점 — 위험 등급과 근거\n" % len(un))
    A.append("| 등급 | 지점 |\n|---|---:|")
    for k in ("높음", "중간", "낮음", U):
        A.append("| %s | %d |" % (k, gc[k]))
    A.append("\n| 파일 | 원장 행 | 종류 | 대상 | 등급 | 영향 | 보호 | 실행 노출 | 근거 |\n|---|---:|---|---|---|---|---|---|---|")
    for r, (lvl, kind, g, expd, why) in graded:
        A.append("| `%s` | %d | %s | %s | %s | %s | %s | %s | %s |" % (r["file"], r["line"], r.get("class"), r.get("target"), lvl, kind, g, expd, why))
    Path(sys.argv[1]).write_text("\n".join(A) + "\n", encoding="utf-8", newline="\n")
    summary = {"points_179": dict(cnt), "files_179": len(per), "grades_237": dict(gc),
               "high": [[r["file"], r["line"], r.get("target"), g[1], g[2], g[3]] for r, g in graded if g[0] == "높음"],
               "unknown_237": [[r["file"], r["line"], r.get("target"), g[4]] for r, g in graded if g[0] == U]}
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
