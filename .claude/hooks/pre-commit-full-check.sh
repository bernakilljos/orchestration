#!/usr/bin/env bash
# pre-commit-full-check.sh — git commit 시 모든 갱신 의무 점검
# 기존 pre-commit-infra-check.sh 를 대체하는 종합 버전
# PreToolUse Bash (git commit 감지) 에서 실행
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

set -uo pipefail

INPUT=$(cat 2>/dev/null || echo '{}')
# 11-15(사이클 1038): 옛 방식('"command":"[^"]*"')은 명령 안의 첫 \" 에서 잘려, git commit 앞에 따옴표가 있으면
#   여기서 exit 0 — 파이썬 디스패처가 커밋으로 넘겨도 회귀 게이트·동반 검사를 통째로 건너뛰었다. JSON 파싱이 정본.
CMD=""
command -v jq >/dev/null 2>&1 && CMD=$(printf '%s' "$INPUT" | jq -r '.tool_input.command // ""' 2>/dev/null)
[ -z "$CMD" ] && CMD=$(printf '%s' "$INPUT" | python -X utf8 -c "import json,sys
try: print(json.load(sys.stdin).get('tool_input',{}).get('command',''))
except Exception: pass" 2>/dev/null)
[ -z "$CMD" ] && CMD=$(echo "$INPUT" | grep -o '"command"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | sed 's/.*"command"[[:space:]]*:[[:space:]]*"//;s/"$//' 2>/dev/null || echo "")

# git commit 아니면 skip
# R396: 'git -C <폴더> commit' 은 종전 'git\s+commit' 에 안 걸려 검사를 통째로 건너뛰었다 (파이썬 판정과 불일치) → 옵션 허용
echo "$CMD" | grep -qE 'git(\s+(-[Cc]\s+("[^"]*"|'"'"'[^'"'"']*'"'"'|\S+)|--[A-Za-z-]+(=\S+)?))*\s+commit' || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$(pwd)}"
cd "$PROJECT_DIR" || exit 0

# R396 (2026-11-30): 'cd <다른 저장소> && git commit' · 'git -C <다른 저장소> commit' 도 kit 저장소의 스테이징·회귀 기록으로
#   판정해, kit 에 남은 회귀(무관한 작업)가 다른 저장소(INotification) 커밋을 막았다 → 실제 커밋하는 저장소 기준으로 검사한다.
#   그 저장소에 회귀 게이트가 있으면 그 저장소의 게이트 기록을 요구한다 (검사 생략 아님).
COMMIT_DIR=$(printf '%s' "$CMD" | python -X utf8 -c "import re,sys
c=sys.stdin.read()
A=r'(?:\"[^\"]*\"|\'[^\']*\'|[^\s;&|]+)'
m=re.search(r'git(?:\.exe)?((?:\s+(?:-[Cc]\s+'+A+r'|--[\w-]+(?:=\S+)?))*)\s+commit(?![\w-])',c)
if not m: sys.exit()
strip=lambda s:s.strip().strip('\"').strip(\"'\")
gc=re.findall(r'-C\s+('+A+')',m.group(1))
if gc: print(strip(gc[-1])); sys.exit()
cds=re.findall(r'(?:^|[;&|(\n])\s*cd\s+(\"[^\"]+\"|\'[^\']+\'|[^\s;&|]+)',c[:m.start()])
if cds: print(strip(cds[-1]))" 2>/dev/null)
# 명령에 경로가 없으면 훅 입력의 현재 작업 폴더(cwd · Claude Code 공통 입력 필드)가 커밋 위치
if [ -z "$COMMIT_DIR" ]; then
  COMMIT_DIR=$(printf '%s' "$INPUT" | python -X utf8 -c "import json,sys
try: print(json.load(sys.stdin).get('cwd') or '')
except Exception: pass" 2>/dev/null)
fi
if [ -n "$COMMIT_DIR" ]; then
  KIT_TOP=$(git rev-parse --show-toplevel 2>/dev/null)
  COMMIT_TOP=$(git -C "$COMMIT_DIR" rev-parse --show-toplevel 2>/dev/null)
  if [ -n "$COMMIT_TOP" ] && [ "$COMMIT_TOP" != "$KIT_TOP" ]; then
    PROJECT_DIR="$COMMIT_TOP"
    cd "$PROJECT_DIR" || exit 0
  fi
fi

# R375 641ed5fa: 보고서 전용 커밋이 별도 인덱스(`GIT_INDEX_FILE=<경로> git commit …`)를 쓰면 그 인덱스로 판정한다 —
#   기본 인덱스에 올라 있는 무관한 코드·만료된 게이트 기록 때문에 보고서 게시가 막히던 교착 (12-06 23:30 실측).
#   명령 앞에 직접 붙인 리터럴 경로 + 실존 파일만 인정 (변수·없는 파일 = 기본 인덱스 그대로 · 검사 자체는 생략하지 않음).
#   de635b7d P0: 검사기 3종(이 파일 · secret-scan.sh · sec_scan pre-commit-secrets.sh) 공통 형식 — 따옴표·공백·변수 없는 실존 경로만 ·
#   명령에 GIT_INDEX_FILE 이 있는데 이 형식이 아니면 기본 인덱스로 대신 판정하지 않고 차단 (검사기마다 다른 인덱스를 보는 일 방지)
if printf '%s' "$CMD" | grep -q 'GIT_INDEX_FILE'; then
  IDX=$(printf '%s' "$CMD" | grep -oE 'GIT_INDEX_FILE=[^[:space:]"'"'"'$;&|`\\]+[[:space:]]+git[[:space:]]+commit' | head -1 \
    | sed -E 's/^GIT_INDEX_FILE=//; s/[[:space:]]+git[[:space:]]+commit$//')
  # c72fa645 (12-11 재현): 첫 인덱스만 보아 한 명령의 둘째 커밋(다른 인덱스·기본 인덱스)이 검사 없이 들어갔다 → 커밋이 정확히 1개일 때만 인정
  NC=$(printf '%s' "$CMD" | grep -oE 'git(\.exe)?([[:space:]]+-[^[:space:]]+([[:space:]]+[^-[:space:]][^[:space:]]*)?)*[[:space:]]+commit([^A-Za-z0-9_-]|$)' | wc -l)
  if [ -z "$IDX" ] || [ ! -f "$IDX" ] || [ "$NC" -ne 1 ]; then
    echo "[X] [BLOCK] 별도 인덱스(GIT_INDEX_FILE) 형식 확인 불가 — 따옴표·공백·변수 없는 실존 경로를 git commit 바로 앞에만 허용" >&2
    exit 2
  fi
  export GIT_INDEX_FILE="$IDX"
fi

# 12-22 결함 찾기 #1: quotePath 기본값이면 한글 이름이 "\355…py" 로 나와 아래 확장자 판정(6번 게이트 요구)이 빠졌다
STAGED=$(git -c core.quotePath=false diff --cached --name-only 2>/dev/null)
MISSING=""

# 0. 3b9fedc3 P0 REPORT-SYNC (12-18): 협업 보고서를 커밋하면 같은 트리의 state.json report_blob 과 일치해야 한다
#    (report 뒤 절을 더 붙여 보고서만 push → 원격 blob ≠ 원장 → report-pushed 관측 불성립). 비교 정본 = ai-collab-report.py report-sync-check
#    24445c34: state.json 만 스테이징해도 report_blob 참조가 바뀌면 대조해야 하므로 state 스테이징도 호출 (참조 변화 없으면 검사기가 0)
if echo "$STAGED" | grep -qE '^\.ai-collab/(reports/[^/]+\.md|state\.json)$' && [ -f .claude/scripts/ai-collab-report.py ]; then
  if ! SYNC_OUT=$(python -X utf8 .claude/scripts/ai-collab-report.py report-sync-check 2>&1); then
    echo "[X] [BLOCK] $SYNC_OUT" >&2
    exit 2
  fi
fi

# 12-26 R1149: 1·3·4번(guide.txt·settings.json·BUILD.md 동반)은 키트 배포 문서 규칙 — 전파 대상의 제품 커밋에는 적용하지 않는다
#   (대상이 자기 setup/·scripts 폴더를 가져도 키트 문서를 요구하던 것) · 판정 정본 lib/paths.py is-kit (종료 코드 0 = 키트)
#   판정 못 하면(파이썬·모듈 없음) 종전처럼 키트로 보고 적용
IS_KIT=1
if [ -f .claude/scripts/lib/paths.py ] && PYK=$(command -v python || command -v python3); then
  "$PYK" -X utf8 .claude/scripts/lib/paths.py is-kit . >/dev/null 2>&1; [ $? -eq 1 ] && IS_KIT=0
fi

# 1. plugins/hooks/scripts 변경 -> guide.txt 필수
if [ "$IS_KIT" = 1 ] && echo "$STAGED" | grep -qE '^(plugins/|\.claude/hooks/|\.claude/scripts/|setup/)'; then
  echo "$STAGED" | grep -q "^guide.txt" || MISSING="$MISSING\n  - guide.txt (§6-§12-§17)"
  # 2026-10-09: 통계가 이미 최신이면 CLAUDE.md 는 바뀔 게 없어 stage 할 수 없는데도 늘 요구해, 같은 날 두 번째
  #   스크립트 수정 커밋이 매번 막혔다. 통계를 다시 계산해 CLAUDE.md 가 실제로 바뀔 때(또는 바뀐 채 stage 안 됐을 때)만 요구한다.
  # R351 F2 (2026-11-20): 종전엔 커밋 검사 도중 auto-update-stats.sh 가 CLAUDE.md 를 고쳤다 (검사가 파일을 쓰는 구조) →
  #   갱신은 사전 준비 단계(PRECOMMIT_PREFLIGHT=1 · 회귀 게이트 시작 시)에서만 · 실제 커밋 검사는 --check 로 읽기만 한다.
  if ! echo "$STAGED" | grep -q "^CLAUDE.md" && [ -f .claude/scripts/auto-update-stats.sh ]; then
    if [ "${PRECOMMIT_PREFLIGHT:-0}" = 1 ]; then
      bash .claude/scripts/auto-update-stats.sh >/dev/null 2>&1
      git diff --quiet -- CLAUDE.md 2>/dev/null || MISSING="$MISSING\n  - CLAUDE.md (AUTO-STATS 라인 — 사전 준비에서 방금 갱신했으니 git add CLAUDE.md)"
    elif ! bash .claude/scripts/auto-update-stats.sh --check >/dev/null 2>&1 || ! git diff --quiet -- CLAUDE.md 2>/dev/null; then
      MISSING="$MISSING\n  - CLAUDE.md (AUTO-STATS 라인 갱신 필요 — bash .claude/scripts/auto-update-stats.sh 실행 후 git add CLAUDE.md · 이 검사는 파일을 고치지 않음)"
    fi
  fi
fi

# 2. 플러그인 manifest -> marketplace.json (R350 · 2026-11-20: 종전엔 plugin.json 이 조금만 바뀌어도 marketplace 를 요구해
#    버전을 억지로 올리게 만들었고, 그 JSON 변경이 회귀 게이트를 다시 돌게 했다 → 스테이징된 manifest 와 marketplace 항목을
#    대조해 실제로 어긋날 때(미등록·버전 다름)만 요구 · 둘 다 index(스테이징) 내용으로 비교)
PLUGINS_CHANGED=$(echo "$STAGED" | grep -E '^plugins/[^/]+/plugin\.json$')
if [ -n "$PLUGINS_CHANGED" ]; then
  MP_ISSUES=$(printf '%s\n' "$PLUGINS_CHANGED" | python -X utf8 -c "import json,subprocess,sys
def show(p):
    r=subprocess.run(['git','show',':'+p],capture_output=True,text=True,encoding='utf-8',errors='replace')
    return json.loads(r.stdout) if r.returncode==0 else None
mp=show('.claude-plugin/marketplace.json') or {}
idx={x.get('name'):x for x in mp.get('plugins',[]) if isinstance(x,dict)}
for p in sys.stdin.read().split():
    m=show(p)
    if not m: continue
    e=idx.get(m.get('name'))
    if e is None: print('%s 미등록'%m.get('name'))
    elif str(e.get('version'))!=str(m.get('version')): print('%s 버전 %s != manifest %s'%(m.get('name'),e.get('version'),m.get('version')))" 2>/dev/null)
  [ -n "$MP_ISSUES" ] && MISSING="$MISSING\n  - .claude-plugin/marketplace.json ($(echo "$MP_ISSUES" | tr -d '\r' | tr '\n' ' ' | sed 's/ $//'))"
fi

# 3. 새 hook (Added only — Modified bug-fixes 는 settings.json 등록 불필요) -> settings.json
NEW_HOOK=$(git -c core.quotePath=false diff --cached --diff-filter=A --name-only 2>/dev/null | grep -E '^(plugins|\.claude)/.*hooks/.*\.sh$' | head -1)
if [ "$IS_KIT" = 1 ] && [ -n "$NEW_HOOK" ]; then
  echo "$STAGED" | grep -q "settings.json" || MISSING="$MISSING\n  - .claude/settings.json (hook 등록)"
fi

# 4. setup 모듈 변경 -> BUILD.md
if [ "$IS_KIT" = 1 ] && echo "$STAGED" | grep -qE '^setup/modules/'; then
  echo "$STAGED" | grep -q "BUILD.md" || MISSING="$MISSING\n  - setup/BUILD.md (모듈 설명)"
fi

# 5. 레퍼런스 추가 -> sync 실행 확인 (sync 는 commit 전 수동)
# (placeholder — no-op)

# 6. 코드 변경 -> 회귀 방지 게이트 기록이 지금 스테이징 내용과 같아야 (2026-11-09 · A 수정으로 B·C 가 깨지는 것 차단)
#    시험은 훅 시간(5초) 안에 못 돌리므로 regression-gate 가 남긴 기록의 트리 해시·상태만 확인한다.
#    확장자 목록 = independent_verifier._CODE_EXT (2026-11-15 R256: vue·jsx·mjs·cjs·json·java·xml·yml·go 가 빠져
#    게이트가 검사 대상으로 보는 파일만 바꾼 커밋은 이 훅이 게이트를 요구하지 않았다 · 시험이 두 목록을 대조)
#    PRECOMMIT_PREFLIGHT=1 (R350): 회귀 게이트가 시험 전에 이 훅을 미리보기로 불러 동반 파일 누락을 먼저 한 번에 받는다 — 이때는 게이트 자신을 검사하지 않음
#    R375 641ed5fa: .ai-collab/ (협업 보고서·원장 state.json) 은 실행 코드가 아니다 — .json 확장자만으로 코드 게이트를 요구해
#    보고서 게시가 막히던 것 제외 (커밋 대상에 실제 코드가 있으면 종전대로 게이트 필수).
#    12-19 R375 e84cb641: 시험 정책 파일(pytest.ini·tox.ini·.coveragerc)·의존성 목록만 바꾼 커밋도 게이트 요구 + 지문 포함
#    (= independent_verifier._gate_input · 종전 확장자 필터만이라 pytest.ini 수집 범위 변경이 지난 게이트 결과로 통과)
POLICY_RX='(^|/)(pytest\.ini|tox\.ini|\.coveragerc|requirements[^/]*\.txt|constraints[^/]*\.txt|pyproject\.toml|setup\.cfg|Pipfile(\.lock)?|poetry\.lock|uv\.lock|package(-lock)?\.json|pnpm-lock\.yaml|yarn\.lock)$|\.(toml|ini|cfg)$'
if [ "${PRECOMMIT_PREFLIGHT:-0}" != 1 ] && { echo "$STAGED" | grep -v '^\.ai-collab/' | grep -qiE '\.(py|sh|ps1|psm1|bat|cmd|js|ts|tsx|vue|jsx|mjs|cjs|json|java|xml|yml|yaml|go|vbs)$' || echo "$STAGED" | grep -v '^\.ai-collab/' | grep -qiE "$POLICY_RX"; } && [ -f .claude/scripts/lib/independent_verifier.py ]; then
  TREE=$(git write-tree 2>/dev/null || echo "")
  PYBIN=$(command -v python || command -v python3 || echo "")
  if [ -n "$TREE" ] && [ -n "$PYBIN" ]; then
    # 트리가 달라도 코드 파일 지문(code_tree)이 같으면 문서만 더 stage 한 것 — 시험을 다시 돌릴 이유가 없다
    #   (lottoclaude 11-16 21:40: CLAUDE.md AUTO-STATS 날짜 한 줄 때문에 7분 전체 회귀를 재실행하다 dev 회차 61분 시간 초과).
    GATE=$("$PYBIN" -X utf8 -c "import json,sys,subprocess,hashlib
try: d=json.load(open('.claude/state/regression-gate.json',encoding='utf-8'))
except Exception: print('none'); sys.exit()
st=d.get('status')
st='no_tests' if st=='blocked' and (d.get('no_tests') is True or str(d.get('reason') or '').startswith('시험 없음')) else st   # 32차 W8: 표지 우선 (사유 문구가 바뀌어도) · 옛 결과 파일은 문구로
if d.get('status_before_leak') is not None: st='leak'
elif sys.argv[3]=='1' and st in ('pass','preexisting','skip'):   # 12-29: 누출 감시를 «막기» 로 정한 킷은 감시를 거친 결과만 인정 (검증기를 직접 돌리면 감시 기록이 없다)
    m=[]   # 작업 폴더와 커밋될 내용의 정책 중 하나라도 «막기» 면 막는다
    for q in (lambda: open('.claude/config/sandbox-policy.json',encoding='utf-8').read(), lambda: subprocess.run(['git','show',':.claude/config/sandbox-policy.json'],capture_output=True,text=True,encoding='utf-8').stdout):
        try: s=q(); m.append((json.loads(s).get('gate_leak_watch') or {}).get('mode') if s.strip() else None)
        except FileNotFoundError: pass
        except Exception: m.append('block')
    if any(x not in (None,'record','off') for x in m) and (d.get('leak_watch') or {}).get('verdict')!='clean': st='unwatched'
if st in ('pass','preexisting','skip'):   # 12-29: 통과 뒤 같은 트리를 다시 돌리다 강제 종료된 실행은 누출을 비교하지 못했다 → 그 전 통과는 근거가 아니다
    import glob,os   # 규칙은 gate-isolated.py _distrust 와 같다 (문서만 다른 형제 트리는 코드 지문으로 잇는다)
    c=str(d.get('code_tree') or ''); at=d.get('at') or 0
    def code(f):
        try: return json.load(open(f,encoding='utf-8')).get('code')
        except Exception: return None
    if any(os.path.getmtime(f)>at and (os.path.basename(f).split('.')[1]==str(d.get('tree'))[:12] or c and code(f)==c) for f in glob.glob('.claude/state/gate-leak-start.*.json')): st='uncompared'
    vf='.claude/state/gate-void.'+c[:12]+'.json'
    try: v=json.load(open(vf,encoding='utf-8')); v['at']=float(v.get('at') or 0)
    except FileNotFoundError: v={}
    except Exception: v={'code_tree':c,'at':os.path.getmtime(vf)}   # 있는데 못 읽음 = 쓴 시각으로 판단
    if c and v.get('code_tree')==c and (v.get('at') or 0)>at: st='leak'
if d.get('tree')==sys.argv[1]: print(st); sys.exit()
ext=('.py','.sh','.ps1','.psm1','.bat','.cmd','.js','.ts','.tsx','.vue','.jsx','.mjs','.cjs','.json','.java','.xml','.yml','.yaml','.go','.vbs')
out=subprocess.run(['git','-c','core.quotepath=off','ls-files','-s'],capture_output=True,text=True,encoding='utf-8',errors='replace').stdout
import re
pol=re.compile(sys.argv[2],re.I)
rows=[l for l in out.splitlines() if (l.split('\t')[-1].lower().endswith(ext) or pol.search(l.split('\t')[-1])) and not l.split('\t')[-1].startswith('.ai-collab/')]
fp=hashlib.sha1('\n'.join(rows).encode('utf-8')).hexdigest() if rows else ''
print(st if fp and d.get('code_tree')==fp else 'stale')" "$TREE" "$POLICY_RX" "$IS_KIT" 2>/dev/null || echo "none")
    case "$GATE" in
      pass|preexisting|skip) ;;
      no_tests)
        # 12-26 R1149 31차 D1: 전파 대상에 이 게이트가 돌릴 시험(pytest)이 없음(Java·웹 등) — 대상은 «확인 못 함» 표시 후 커밋 계속 · 키트는 종전대로 차단
        if [ "$IS_KIT" = 0 ]; then echo "[확인 못 함] 회귀 게이트가 돌릴 시험이 없음 (.claude/state/regression-gate.json reason) — 이 프로젝트 시험 방법으로 직접 확인 · 커밋은 계속" >&2
        else MISSING="$MISSING\n  - 회귀 방지 게이트 (blocked · 시험 없음): .claude/state/regression-gate.json 의 reason 확인"; fi ;;
      leak) MISSING="$MISSING\n  - 게이트 중 운영 상태 변화로 결과 무효: .claude/state/regression-gate.json 의 reason 확인 → python -X utf8 .claude/scripts/gate-isolated.py 다시 실행" ;;
      uncompared) MISSING="$MISSING\n  - 통과 뒤 같은 트리를 돌리다 끝난 실행의 운영 상태 비교를 아직 못 함: python -X utf8 .claude/scripts/gate-isolated.py 다시 실행" ;;
      unwatched) MISSING="$MISSING\n  - 운영 상태 감시를 거치지 않은 게이트 결과: python -X utf8 .claude/scripts/gate-isolated.py 로 다시 실행" ;;
      syntax_error) MISSING="$MISSING\n  - 변경 소스 문법 오류: .claude/state/regression-gate.json 의 syntax_errors 파일을 고친 뒤 regression-gate 다시 실행" ;;
      unverified)
        # 12-26 R1149: 전파 대상은 제품 개발만 — 검사기 없는 파일(.jsx 등)은 멈추지 말고 «확인 못 함» 표시 후 계속 (키트는 종전대로 차단)
        if [ "$IS_KIT" = 0 ]; then echo "[확인 못 함] 문법 검사기가 없는 변경 파일 — .claude/state/regression-gate.json 의 syntax_unchecked · 커밋은 계속" >&2
        else MISSING="$MISSING\n  - 문법 검사기가 없어 확인 못 한 변경 파일 (.claude/state/regression-gate.json 의 syntax_unchecked) — 검증 완료로 보지 않아 자동 커밋하지 않음 · 사용자가 직접 확인 후 커밋"; fi ;;
      regression) MISSING="$MISSING\n  - 회귀 발견: 수정 전 통과하던 시험이 실패 — .claude/state/regression-gate.json 의 new_failures 원인 수정 후 다시 실행" ;;
      perf_regression|perf_unmeasured) MISSING="$MISSING\n  - 속도 검사 실패 ($GATE): .claude/state/regression-gate.json 의 perf.items 에서 느려진 항목(기준선·상한) 확인 → 원인 고친 뒤 regression-gate 다시 실행" ;;
      *) MISSING="$MISSING\n  - 회귀 방지 게이트 ($GATE): python -X utf8 .claude/scripts/gate-isolated.py 실행 후 커밋 (스테이징을 바꾸면 다시)" ;;
    esac
  fi
fi

# 7. 상태줄 코드 변경 -> Design Ownership Lock (R275 · 승인 구조 = .claude/design-baseline/statusline.json)
#    구조가 바뀌었는데 해제(design-gate.py unlock statusline <사유>) 기록이 없으면 커밋 차단 · 렌더 실패는 미측정(차단 X)
if echo "$STAGED" | grep -qE '(^|/)statusline_context\.py$' && [ -f .claude/scripts/design-gate.py ] && [ -f .claude/design-baseline/statusline.json ]; then
  PYBIN=$(command -v python || command -v python3 || echo "")
  if [ -n "$PYBIN" ]; then
    DG_OUT=$("$PYBIN" -X utf8 .claude/scripts/design-gate.py check statusline 2>&1)
    [ $? -eq 2 ] && MISSING="$MISSING\n  - 상태줄 승인 구조와 다름 (해제 없이 바뀜 = 임의변경): $(echo "$DG_OUT" | head -3 | tr '\n' ' ')"
  fi
fi

# 9. 배치 파일 유형 결함 (12-24 R1128 · 사용자 «심각한 버그») — 스테이징한 .bat/.cmd 를 bat-lint 로 검사 · 위반 = 차단
#    (괄호 블록 안 %errorlevel% · 블록 안 set 후 같은 블록 사용 · errorlevel 0 · tee 뒤 판정 · set 값 공백 · 블록 안 set 의 «)» · shift 뒤 %1)
BATS=$(echo "$STAGED" | grep -iE '\.(bat|cmd)$')
if [ -n "$BATS" ] && [ -f .claude/scripts/bat-lint.py ]; then
  PYBIN=$(command -v python || command -v python3 || echo "")
  if [ -n "$PYBIN" ]; then
    BL_OUT=$(echo "$BATS" | tr '\n' '\0' | xargs -0 "$PYBIN" -X utf8 .claude/scripts/bat-lint.py --staged 2>&1)   # 커밋될 내용(인덱스) 검사
    [ $? -ne 0 ] && MISSING="$MISSING\n  - 배치 파일 결함 (bat-lint): $(echo "$BL_OUT" | head -5 | tr '\n' ' ')"
  fi
fi

# 8. 최근 커밋의 변경을 조용히 되돌리는 스테이징 차단 (2026-12-15 R375 · 문서 독립 게시 ↔ 코드 게이트 분리)
#    별도 인덱스(GIT_INDEX_FILE)로 보고·증거를 먼저 게시하면 HEAD 는 새 문서를 갖지만 기본 인덱스에는 옛 문서가 남는다 →
#    그 인덱스로 코드를 커밋하면 문서가 옛 판으로 되돌아간다 (코드 지문이 같아 6번은 못 잡음 · 임시 저장소 재현 v2→v1).
#    gate-isolated --publish 도 브랜치만 빨리 감아 같은 상황이 생길 수 있다. 판정: 최근 20커밋에서 바뀐 경로 중 스테이징 내용이
#    «그 경로를 마지막으로 바꾼 커밋의 직전 판» 과 같으면(삭제·추가 포함) 되돌림. 고치기: git reset -q HEAD -- <경로> (의도한 되돌림은 git revert).
if [ -n "$STAGED" ]; then
  REVERTS=$(python -X utf8 -c "import subprocess,sys
def g(*a):
    r=subprocess.run(['git','-c','core.quotepath=off',*a],capture_output=True,text=True,encoding='utf-8',errors='replace')
    return r.stdout.strip() if r.returncode==0 else None
recent=set((g('log','-20','--name-only','--format=','HEAD') or '').split('\n'))-{''}
staged=[p for p in (g('diff','--cached','--name-only','HEAD') or '').split('\n') if p in recent]
out=[]
for p in staged[:50]:
    last=g('log','-1','--format=%H','HEAD','--',p)
    if not last: continue
    before=g('rev-parse','-q','--verify',last+'^:'+p)
    now=g('rev-parse','-q','--verify',':'+p)
    if (before or '')==(now or '') and g('rev-parse','-q','--verify',last+'^') is not None:
        out.append(p+' ('+last[:8]+' 이전 판)')
print(' · '.join(out[:5]))" 2>/dev/null)
  [ -n "$REVERTS" ] && MISSING="$MISSING\n  - 최근 커밋 변경을 되돌리는 스테이징: $REVERTS — 별도 게시 뒤 기본 인덱스가 옛 판 · git reset -q HEAD -- <경로> 로 맞춘 뒤 커밋 (의도한 되돌림은 git revert)"
fi

# 10. 줄 끝 섞임 (12-27 결함 점검 영역1 #1) — text·eol 규칙이 붙은 파일인데 커밋될 내용(인덱스)에 CR 이 남음(i/mixed)
#     실측: 패치 도구가 줄 끝을 두 번 바꿔 \r\r\n 이 생겼고, git 정규화 뒤에도 CR 1개가 인덱스에 남아 조용히 커밋될 뻔했다.
#     속성 없는 파일·바이너리(-text)는 원래 섞일 수 있어 보지 않음 · 고치기: 작업본 줄 끝을 고친 뒤 다시 git add
if [ -n "$STAGED" ]; then
  EOLMIX=$(echo "$STAGED" | tr '\n' '\0' | xargs -0 git -c core.quotepath=off ls-files --eol -- 2>/dev/null \
    | awk -F'\t' '$1 ~ /^i\/mixed/ && $1 ~ /attr\/(text|[^ ]*eol=)/ {print $2}' | head -5 | tr '\n' ' ' | sed 's/ $//')
  [ -n "$EOLMIX" ] && MISSING="$MISSING\n  - 줄 끝 섞임 (인덱스에 CR 남음 · LF/CRLF 규칙 파일): $EOLMIX — 작업본 줄 끝을 고친 뒤 다시 git add"
fi
# 10-b. 83차 #1: «git commit -a»·«git add … && git commit» 은 훅이 도는 시점의 인덱스에 아직 없는 작업본이 커밋된다
#       → 그 꼴일 때는 수정된 추적 파일의 작업본 줄 끝(w/mixed)도 본다 (새 파일·경로 지정 커밋은 한계 · 기록)
# 84차 D1·D2: 명령 해석을 python(shlex)으로 — git 전역 옵션 값(-C 경로·-c k=v) 건너뜀 · 따옴표 안 메시지의 « -a» 는 옵션 아님 ·
#   add 는 지정 경로만(«.»·-A·--all·-u 면 수정된 추적 파일 전체) · commit -a/--all/-am 은 수정된 추적 파일 전체
EOLW=$(CMD_10B="$CMD" python -X utf8 -c "import os,re,shlex,subprocess,sys
def run(*a):
    try:
        return subprocess.run(['git','-c','core.quotepath=off',*a],cwd=CWD[0],capture_output=True,text=True,encoding='utf-8',errors='replace').stdout
    except OSError:
        return ''
try:
    toks=shlex.split(os.environ.get('CMD_10B',''),posix=True)
except ValueError:
    toks=os.environ.get('CMD_10B','').split()
segs,cur=[],[]
for t in toks:
    if t in (';','&&','||','|','&'):
        segs.append(cur); cur=[]
    else:
        cur.append(t)
segs.append(cur)
want_all,paths=False,[]
CWD=[None]
for sg in segs:
    if not sg or os.path.basename(sg[0]).lower() not in ('git','git.exe'):
        continue
    i=1
    while i<len(sg) and sg[i].startswith('-'):
        if sg[i]=='-C' and i+1<len(sg): CWD[0]=sg[i+1]
        i+=2 if sg[i] in ('-C','-c','--git-dir','--work-tree','--namespace') else 1
    if i>=len(sg):
        continue
    sub,rest=sg[i],sg[i+1:]
    if sub=='commit':
        j=0
        while j<len(rest):
            t=rest[j]
            if t in ('-m','--message','-F','--file','-C','-c','--author','--date','-t','--template'):
                j+=2; continue
            if t in ('-a','--all') or re.match(r'^-[A-Za-z]*a[A-Za-z]*$',t) and not t.startswith('--'):
                want_all=True
            j+=1
    elif sub=='add':
        ps=[t for t in rest if not t.startswith('-')]
        if any(t in ('-A','--all','-u','--update') for t in rest) or any(x in ('.','*',':/') for x in ps):
            want_all=True
        paths+=ps
if want_all:
    files=[f for f in run('diff','--name-only','-z').split(chr(0)) if f]
else:
    files=[f for f in paths if os.path.isfile(os.path.join(CWD[0] or '.',f))]
if not files:
    sys.exit(0)
eol=run('ls-files','--eol','--',*files)
out=[]
for ln in eol.splitlines():
    meta,_,f=ln.partition(chr(9))
    if not re.search(r'attr/(text|[^ ]*eol=)',meta):
        continue
    try:
        if re.search(rb'\\r(?!\\n)',open(os.path.join(CWD[0] or '.',f),'rb').read()): out.append(f)
    except OSError:
        pass
print(' '.join(out[:5]))" 2>/dev/null)
if true; then
  [ -n "$EOLW" ] && MISSING="$MISSING\n  - 줄 끝 섞임 (커밋될 작업본에 CR 섞임 · LF/CRLF 규칙 파일): $EOLW — 작업본 줄 끝을 고친 뒤 커밋"
fi

if [ -n "$MISSING" ]; then
  # 사유는 stderr 로 — exit 2 일 때 Claude 에게 돌아가는 것은 stderr 뿐 (2026-10-16, stdout 이라 사유가 사라졌다)
  cat >&2 <<MSG

[X] [BLOCK] 커밋 시 갱신 누락 감지!

  다음 파일을 같이 stage 하세요:
$(echo -e "$MISSING")

$( [ "$IS_KIT" = 1 ] && printf '%s\n%s' "  배포용 솔루션 규칙: 기능 변경과 관련 문서는 같은 커밋에." "  bugfix 라도 guide.txt 해당 절에 한 줄(무엇이 왜 바뀌었나) 을 적고 같이 stage 한다 — --no-verify 금지." || echo "  --no-verify 금지.")

MSG
  exit 2
fi

exit 0
