#!/usr/bin/env python
"""R375 a3137f0e — 스캔(a3137f0e_env_scan.json)·실측(a3137f0e_env_probe.json) 결과로 원장 md 생성 (손으로 쓴 수치 없음).

사용: python -X utf8 a3137f0e_build_ledger.py [compile_rc_json]
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[2]
scan = json.loads((HERE / "a3137f0e_env_scan.json").read_text(encoding="utf-8"))
probe = json.loads((HERE / "a3137f0e_env_probe.json").read_text(encoding="utf-8"))
runlog = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")) if len(sys.argv) > 1 else {}
S = scan["summary"]
P = scan["points"]

CLS_W = {"exec_git": 5, "head_sha": 5, "exec_svn": 5, "vcs_marker": 4, "exec_shell": 3, "shell_true": 3,
         "env_project_dir": 2, "abs_path": 2, "py_version": 0}
CAD_W = {"매 도구 호출": 4, "매 프롬프트": 4, "매 세션": 3, "매 응답 종료": 3, "이벤트": 1}


def esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def route(pt):
    r = pt.get("caller_route") or {}
    if not r:
        return "호출자 미확인"
    direct = [e for e, how in r.items() if how.startswith("직접")]
    if direct:
        return "직접: " + ", ".join(direct[:2]) + (f" 외 {len(direct) - 2}" if len(direct) > 2 else "")
    e, how = next(iter(r.items()))
    return f"{e} ({how})" + (f" 외 {len(r) - 1}" if len(r) > 1 else "")


def score(pt):
    s = CLS_W.get(pt["class"], 0) * 10
    s += max([CAD_W.get(c, 0) for c in pt["cadence"]] or [0]) * 3
    if any(how.startswith("직접") for how in (pt.get("caller_route") or {}).values()):
        s += 3
    if pt["handling"].get("status") == "none":
        s += 4
    if pt["tests"] == ["없음"]:
        s += 2
    return s


hook_unh = [p for p in P if p["hook_path"] and not p["handling"]["handled"]]
hook_unh.sort(key=lambda p: (-score(p), p["file"], p["line"]))

# 상위 10 (파일당 최대 2)
top, per, seen_fl = [], Counter(), set()
for p in hook_unh:
    if per[p["file"]] >= 2 or (p["file"], p["line"]) in seen_fl:
        continue
    seen_fl.add((p["file"], p["line"]))
    per[p["file"]] += 1
    top.append(p)
    if len(top) == 10:
        break

# CI·설치 Python 버전 (파일에서 읽음)
ci = KIT / ".github" / "workflows" / "test-matrix.yml"
ci_txt = ci.read_text(encoding="utf-8") if ci.is_file() else ""
m = re.search(r"python-version:\s*\[([^\]]+)\]", ci_txt)
ci_versions = [v.strip().strip("'\"") for v in m.group(1).split(",")] if m else []
setup_py = []
for f in sorted((KIT / "setup").rglob("*")):
    if f.suffix.lower() in (".bat", ".ps1", ".sh", ".iss", ".md") and f.is_file() and "bak" not in f.name:
        for i, ln in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if re.search(r"(?i)python[^\n]{0,20}3\.\d+", ln):
                setup_py.append(f"{f.relative_to(KIT).as_posix()}:{i}: {ln.strip()[:100]}")
min_ci = min(ci_versions, key=lambda v: tuple(int(x) for x in v.split("."))) if ci_versions else "미확인"
rt = S.get("py_runtime_api_files", {})

L = []
w = L.append
w("# R375 a3137f0e — 환경 의존성 원장 (기계적 전수)")
w("")
w("> 생성: `a3137f0e_build_ledger.py` (스캔 `a3137f0e_env_scan.py` → `a3137f0e_env_scan.json` · 실측 `a3137f0e_env_probe.py` → "
  "`a3137f0e_env_probe.json`). 이 문서의 수치는 전부 위 JSON 에서 계산 · 손으로 쓴 수치 없음.")
w("> 연관: a56dc4a2 (Git only / SVN only / both / neither) · b21c6162 (형상관리 NONE 에서도 기능 동작). 앞 초안(지점 20개)은 이 문서로 대체.")
w("> 판정 한계: 실패 처리 여부는 **정적 근사** (py = 같은 함수 안 가장 가까운 try·`.returncode`·`shutil.which`·같은 모듈 래퍼 함수의 try/returncode · "
  "셸 = 같은 줄 `||`·조건문·다음 3줄 `$?`/errorlevel·ps1 try 블록·파일 앞 25줄 `.git` 가드 · heredoc 본문은 실행 아님으로 제외). 호출자 매핑 = settings.json 직접 등록 + tool-dispatch/prompt-dispatch 표 + "
  "실행 코드 안 파일명 문자열·import 참조로 전파 (주석·docstring·echo 줄 제외) → «경유» 는 [추정].")
w("")
w("## 1. 요약")
w("")
w(f"- 스캔 파일: {S['files_scanned']} ({', '.join(f'{k} {v}' for k, v in S['files_by_ext'].items() if v)}) · 지점 있는 파일 {S['files_with_points']} · 스캔 오류 {len(S['scan_errors'])}")
w(f"- **총 지점: {S['total_points']}** · 실패 처리 없음(정적 판정) {S['unhandled_total']}")
w(f"- 훅 경로(어떤 훅 이벤트에서 직접·경유 실행) 지점 {S['hook_path_points']} · **그중 실패 처리 없음 {S['hook_path_unhandled']}** · 훅 이벤트에 매핑된 파일 {S['hook_files_mapped']} (직접 등록 {S['direct_entry_files']})")
w("")
w("| 분류 | 뜻 | 전체 | 처리 없음 | 훅 경로 처리 없음 |")
w("|---|---|---|---|---|")
DESC = {"exec_git": "git 실행", "exec_svn": "svn 실행", "exec_shell": "bash/sh/cmd/powershell 실행", "shell_true": "subprocess shell=True",
        "vcs_marker": ".git/.svn 경로 검사", "head_sha": "rev-parse·HEAD·SHA", "env_project_dir": "CLAUDE_PROJECT_DIR",
        "py_version": "sys.version 검사", "abs_path": "절대경로 리터럴(홈·드라이브)"}
for c, n in S["by_class"].items():
    w(f"| {c} | {DESC.get(c, '')} | {n} | {S['unhandled_by_class'].get(c, 0)} | {S['hook_path_unhandled_by_class'].get(c, 0)} |")
st = Counter(p["handling"].get("status") for p in hook_unh)
w("")
w(f"훅 경로 무처리 {len(hook_unh)} 의 성격: 처리 전혀 없음 {st.get('none', 0)} · 셸에서 stderr 만 버리고 빈 출력으로 계속(silent) {st.get('silent', 0)}.")
cad = Counter(c for p in hook_unh for c in (p["cadence"] or ["?"]))
w("주기별(중복 포함): " + " · ".join(f"{k} {v}" for k, v in cad.most_common()))
w("")
w("## 2. 결함 후보 상위 10 (훅 경로 · 실패 처리 없음 · 점수 = 분류·주기·직접 등록·무처리·시험 없음 가중 · 파일당 2개 · 같은 줄 1개)")
w("")
w("| # | 파일:줄 | 함수 | 분류 | 호출 경로 | 내용 | 관련 시험 |")
w("|---|---|---|---|---|---|---|")
for i, p in enumerate(top, 1):
    w(f"| {i} | `{p['file']}:{p['line']}` | {esc(p['func'])} | {p['class']} | {esc(route(p))} | `{esc(p['detail'][:70])}` | {esc(p['tests'][0])} |")
w("")
NOTES = {  # 상위 후보 원문 Read 확인 메모 (수치 아님 · 정적 판정 보정)
    ".claude/hooks/stop-six-guards.sh:26": "오탐 — :28 `if ! git rev-parse HEAD` 뒤 find 기반 지문으로 대체 (여러 줄 처리라 정적 판정이 못 봄)",
    ".claude/hooks/stop-six-guards.sh:27": "오탐 — 위와 같은 블록 (:28 대체 경로)",
    ".claude/hooks/pre-install-lock.sh:33": "실제 공백 — :31 `command -v git` 은 도구 존재만 확인 · git 작업본이 아니면(SVN·없음) status 실패가 0건으로 읽혀 «미커밋 없음» = 미측정을 정상으로 판정 (b21c6162)",
    ".claude/hooks/check-infra-sync.sh:13": "실제 공백 — git 이 아니면 CHANGED 빈 값 → :19 exit 0 (인프라 변경 검사 조용히 생략 · SVN 대상에서 미측정)",
    "plugins/exec_session_guard/hooks/outbox-write.sh:30": "경미 — 비git 이면 최근 커밋 빈 값 기록 (미측정 표기 없음)",
    "plugins/exec_session_guard/hooks/outbox-write.sh:31": "경미 — 비git 이면 변경 수 빈 값 (0 과 구분 안 됨)",
    ".claude/scripts/ai-collab-report.py:242": "오탐 가능 — HEAD 는 `_is_ancestor` 래퍼 인자 · 래퍼가 다른 함수(_git 계열)를 거쳐 처리하는지 1단계만 봄 [추정]",
    ".claude/scripts/ai-collab-report.py:515": "오탐 가능 — 위와 같음 [추정]",
    ".claude/scripts/sync-to-team.sh:52": "`&&` 연쇄 안 · 실패 시 다음 분기로 넘어감 — 정적 판정은 `||` 만 처리로 봄 [추정]",
    ".claude/scripts/sync-to-team.sh:53": "위와 같음 [추정]",
}
w("")
w("상위 10 원문 확인 메모:")
w("")
for p in top:
    k = f"{p['file']}:{p['line']}"
    w(f"- `{k}`: {NOTES.get(k, '원문 확인 안 함 [미확인]')}")
w("")
w("## 3. 4환경 실측 (임시 복사본 · CLAUDE_PROJECT_DIR·HOME·USERPROFILE·CLAUDE_CONFIG_DIR = 임시 폴더)")
w("")
w(f"Python {probe['python']} · 환경 준비: " + " / ".join(f"{k}: {', '.join(v) or '빈 폴더'}" for k, v in probe["envs"].items())
  + f" · 임시 폴더 삭제 {probe['temp_removed']}")
w("")
w("| 환경 | 진입점 | rc | 초 | stdout 첫 줄 | stderr 첫 줄 | Traceback |")
w("|---|---|---|---|---|---|---|")
for r in probe["results"]:
    w(f"| {r['env']} | {esc(r['entry'])} | {r['rc']} | {r['sec']} | {esc(r['stdout_first'][:90])} | {esc(r['stderr_first'][:90]) or '(없음)'} | {r['stderr_has_traceback']} |")
bad = [r for r in probe["results"] if r["rc"] not in (0, 2) or r["stderr_has_traceback"]]
noisy = [r for r in probe["results"] if r["stderr_first"].startswith("fatal:")]
w("")
w(f"- rc 0·2 외 또는 Traceback: {len(bad)}건 · git `fatal:` 이 stderr 로 새어 나온 실행: {len(noisy)}건 ({', '.join(sorted({r['env'] + '/' + r['entry'][:2] for r in noisy}))})")
w(f"- 실측 동안 실제 저장소 `.claude/state`·`logs` 에서 수정 시각이 바뀐 파일 {len(probe['real_repo_state_logs_changed_during_probe'])}개 — "
  "이 세션 자신의 도구 훅·상태줄 기록 파일(bash_commands.log·tool-dispatch.log·statusline·band 등)로 실측 진입점과 구분 불가 · 진입점은 복사본 경로로만 실행 (참고)")
w("- 한계: «git 도구 자체가 PATH 에 없음» 환경은 실측하지 않음 (네 환경 모두 git 설치 머신) · svn 미설치라 `.svn` 은 표식만.")
w("")
w("## 4. 앞 초안의 'Python<3.9 is_relative_to crash' 주장 판정")
w("")
w(f"- CI 시험 매트릭스(`.github/workflows/test-matrix.yml`): {ci_versions} → 실제 지원 최소 = **{min_ci}**")
w(f"- setup/ 의 Python 버전 언급: {len(setup_py)}건 — " + ("; ".join(setup_py[:3]) if setup_py else "없음"))
w(f"- 문법 최저(feature_version) 분포: {S['py_grammar_floor_counts']} (문법만 · 런타임 API 는 아래)")
w("- 런타임 API 요구(정규식·주석 제외 안 함 [추정]): " + " · ".join(f"{k}+ {len(v)}파일" for k, v in rt.items()))
w(f"- 판정: `is_relative_to` 등 3.9 API 사용 파일 {len(rt.get('3.9', []))}개는 지원 최소 {min_ci} 보다 낮은 요구라 **결함 아님** "
  f"(Python<3.9 는 지원 범위 밖). 3.12 전용 API 언급 파일 {rt.get('3.12', [])} 는 3.11 이 지원 범위 안이므로 별도 확인 대상 [추정 — 정규식 근사].")
w("")
w("## 5. 훅 경로 · 실패 처리 없는 지점 전체")
w("")
w("열: 가정 / 예상(git없음·SVN만·둘다·없음 — 분류 규칙 기반 [추정]) / 대체 경로 / 관련 시험. 예상 문구는 분류별 공통이라 표 아래 범례로 뺐다.")
w("")
w("| 파일:줄 | 함수 | 분류 | 처리 | 호출 경로 | 주기 | 내용 | 관련 시험 |")
w("|---|---|---|---|---|---|---|---|")
for p in sorted(hook_unh, key=lambda p: (p["file"], p["line"])):
    w(f"| `{p['file']}:{p['line']}` | {esc(p['func'])} | {p['class']} | {p['handling'].get('status')} | {esc(route(p))} | "
      f"{'·'.join(p['cadence'])} | `{esc(p['detail'][:60])}` | {esc('; '.join(p['tests'][:2]))} |")
w("")
w("### 범례 — 분류별 가정·환경 예상 동작·대체 경로 (무처리 기준)")
w("")
w("| 분류 | 현재 가정 | git없음 | SVN만 | 둘 다 | 없음 | 대체 경로(개선 제안 · 소스 수정 안 함) |")
w("|---|---|---|---|---|---|---|")
seen = set()
for p in hook_unh:
    if p["class"] in seen:
        continue
    seen.add(p["class"])
    e = p["expected"]
    w(f"| {p['class']} | {esc(p['assumption'])} | {esc(e['git없음'])} | {esc(e['SVN만'])} | {esc(e['둘다'])} | {esc(e['없음'])} | {esc(p['alt_path'])} |")
w("")
w("## 6. 나머지 지점")
w("")
w(f"처리 있음·훅 경로 밖 지점 {S['total_points'] - len(hook_unh)}개는 `a3137f0e_env_scan.json` 의 `points` (필드: file·line·func·class·detail·handling·callers·caller_route·cadence·"
  "hook_path·target·assumption·alt_path·expected·tests) 참조. 파일→이벤트 매핑 = `file_events` · 참조 그래프 = `edges`.")
w("")
w("## 7. 검증 기록")
w("")
for k, v in runlog.items():
    w(f"- {k}: {v}")
w("")
(HERE / "a3137f0e_env_dependency_ledger.md").write_text("\n".join(L) + "\n", encoding="utf-8")
print(f"rows_hook_unhandled={len(hook_unh)} top={len(top)} lines={len(L)}")
