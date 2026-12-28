#!/bin/bash
# HOOK-00 — Init: 프로젝트 첫 셋업
# .claude/scripts/init.bat 가 있으면 호출, 없으면 기본 폴더만 생성
set -e

# 12-25: 인자 없이 등록돼(settings.json) 현재 폴더 기준이던 것 → 압축 직후 작업 폴더가 하위(.claude/scripts/tests)면 그 아래 .claude/ 빈 폴더를 만들었다 → 공식 CLAUDE_PROJECT_DIR 우선
PROJECT="${1:-${CLAUDE_PROJECT_DIR:-$(pwd)}}"
INIT_BAT="$PROJECT/.claude/scripts/init.bat"

# 기본 폴더 (idempotent)
mkdir -p "$PROJECT/docs/adr" \
         "$PROJECT/docs/deploy-history" \
         "$PROJECT/docs/screens" \
         "$PROJECT/.claude/context-cache" \
         "$PROJECT/.claude/tasks" \
         "$PROJECT/.claude/learning"

# 12-26 R1149: 전파 대상(키트 저장소가 아닌 곳)이면 «이 프로젝트의 제품 개발만» 규칙을 맨 앞에 (판정 정본 lib/target_scope · 키트에선 출력 없음)
_h00_py=$(command -v python 2>/dev/null || command -v python3 2>/dev/null || true)
if [ -n "$_h00_py" ] && [ -f "$PROJECT/.claude/scripts/lib/target_scope.py" ]; then
  if _h00_rules=$("$_h00_py" -X utf8 "$PROJECT/.claude/scripts/lib/target_scope.py" session-rules "$PROJECT" 2>/dev/null); then
    if [ -n "$_h00_rules" ]; then printf '%s\n' "$_h00_rules"; H00_IS_TARGET=1; fi
  else
    echo "[전파 대상 규칙] 확인 못 함 (판정 모듈 실행 실패) — 이 프로젝트의 제품 개발만 하고 키트 파일은 고치지 않는다"
    [ -f "$PROJECT/.claude/state/kit-merge-manifest.json" ] && H00_IS_TARGET=1   # 36차 #15: python 없음 분기와 같게
  fi
elif [ -f "$PROJECT/.claude/state/kit-merge-manifest.json" ]; then
  echo "[전파 대상 규칙] 확인 못 함 (python 없음) — 이 프로젝트의 제품 개발만 하고 키트 파일은 고치지 않는다"
  H00_IS_TARGET=1
fi

# 2026-12-03 R594: SessionStart 에서 10.7초로 3회 버려짐 — init.bat 은 cmd.exe + where.exe 6번(빈 기계 0.5초)이라
#   훅 28개가 함께 뜨면 프로세스 생성이 밀렸다. 같은 일(폴더·deploy-config·CLI 확인)을 bash 내장으로 같은 출력으로 한다 (0.02초).
#   where 처럼 PATHEXT(.exe·.cmd·.bat) 도 찾는다 (codex-a·gemini-a 는 .bat 만 있다). 예전 방식: HOOK00_USE_INIT_BAT=1
_h00_has() { local e; for e in "" .exe .cmd .bat; do command -v "$1$e" >/dev/null 2>&1 && return 0; done; return 1; }
if [ -f "$INIT_BAT" ] && [ "${HOOK00_USE_INIT_BAT:-0}" != "1" ]; then
  printf '\n==============================\n HOOK-00 Init\n==============================\n[OK] Folders ready\n'
  if [ ! -f "$PROJECT/.claude/deploy-config.env" ]; then
    if [ -f "$PROJECT/.claude/deploy-config.env.example" ]; then
      cp "$PROJECT/.claude/deploy-config.env.example" "$PROJECT/.claude/deploy-config.env" 2>/dev/null \
        && echo "[OK] deploy-config.env created - edit server info"
    fi
  else
    echo "[OK] deploy-config.env exists"
  fi
  printf '\n=== CLI Check ===\n'
  _h00_has claude   && echo "[OK] claude    " || echo "[X]  claude    - https://docs.anthropic.com/claude-code"
  _h00_has codex    && echo "[OK] codex     " || echo "[X]  codex     - npm install -g @openai/codex"
  _h00_has codex-a  && echo "[OK] codex-a   " || echo "[X]  codex-a   - npm install -g @openai/codex"
  _h00_has gemini   && echo "[OK] gemini    " || echo "[X]  gemini    - npm install -g @google/gemini-cli"
  _h00_has gemini-a && echo "[OK] gemini-a  " || echo "[X]  gemini-a  - npm install -g @google/gemini-cli"
  _h00_has git      && echo "[OK] git       " || echo "[X]  git       - https://git-scm.com"
  printf '\n[DONE] Init complete\n'
elif [ -f "$INIT_BAT" ]; then
  if command -v cmd.exe >/dev/null 2>&1; then
    cmd.exe //c "$INIT_BAT" "$PROJECT" 2>&1 || echo "[HOOK-00] init.bat 실행 실패 (계속 진행)"
  else
    echo "[HOOK-00] cmd.exe 없음 - init.bat 건너뜀"
  fi
else
  echo "[HOOK-00] init.bat 없음 - 기본 폴더만 생성"
fi

# Stack 자동 감지 (정보 출력만)
if [ -f "$PROJECT/package.json" ]; then
  if grep -q '"vue".*"\^3' "$PROJECT/package.json" 2>/dev/null; then
    echo "[HOOK-00] Detected: Vue 3"
  elif grep -q '"vue".*"\^2' "$PROJECT/package.json" 2>/dev/null; then
    echo "[HOOK-00] Detected: Vue 2"
  fi
fi
[ -f "$PROJECT/pom.xml" ] && echo "[HOOK-00] Detected: Spring Boot"

# === 전수조사 위반 방지 reminder (매 세션 강제 노출 — 5중 박기 중 1) ===
# 2026-11-18 R302: /clear·/compact 때도 SessionStart 가 다시 돌아 이 8.5KB 배너가 매번 다시 실렸다 (내용 = 매 요청 자동 로드되는
#   CLAUDE.md § 7 과 같음 · compact 뒤에도 CLAUDE.md 는 다시 실림) → 실제 세션 시작(startup·resume)에서만 출력
HOOK_IN=""
[ -t 0 ] || HOOK_IN="$(cat 2>/dev/null || true)"
case "$HOOK_IN" in
  *'"source":"clear"'*|*'"source": "clear"'*|*'"source":"compact"'*|*'"source": "compact"'*)
    # 2026-11-18 R303: compact 는 세션 ID 가 그대로라, 요약으로 대화에서 사라진 안내 문단(대상 확정 등)을
    #   prompt-dispatch 중복 방지가 20분간 다시 넣지 않았다 → 이 세션의 «이미 넣은 문단» 기록을 지워 다음 프롬프트에 다시 실림
    SID="${HOOK_IN#*\"session_id\"}"; SID="${SID#*\"}"; SID="${SID%%\"*}"
    case "$SID" in
      *[!A-Za-z0-9_-]*|'') ;;
      *) rm -f "${CLAUDE_PROJECT_DIR:-$PROJECT}/.claude/state/prompt-inject.d/$SID.json" 2>/dev/null ;;
    esac
    exit 0 ;;
esac
cat <<'REMINDER'

==============================
 [WARN] 재발 방지 헌장 (CLAUDE.md § 7) — 세션 강제 로드
==============================
A (하드코딩-폴백): A1 하드경로 X - A2 산식 없는 %-상수 X - A3 배선 없는 UI X - A4 정본 1곳 - A5 기존 자산 재사용
B (검증): B1 검사 0건≠통과 - B3 육안+픽셀 - B6 수정 후 자동 검증 - B7 smoke test 의무 - B8 페이지 fit - B11 이중 검증 (mojibake+백업)
C (운영 안전): C1 운영 변경 적용 전 판정 - C4 미커밋 누적 X - C6 위험 작업 approval-gate - C7 멈춤 방지 - C10 install 순서
D (조사-보고): **D0 대상 확정 0순위** - D6 중간 확인 X - **D7 전수조사=100% Read** - D11 회피 X - D12 기준 일관성
E (UI/UX): E1 LAYOUTSPEC - E4 정본 1곳 - E5 8섹션 - E6 -v2/-v3 X (원본 덮어쓰기)
F (kit 고유): F1 .claude/ 직접 X - F3 Zero-touch - F5 auto-planner 5단계 - **F6 함수-훅-룰 중복 X** - **F7 감정 매핑 자동**

상세: .claude/rules/*.md - CLAUDE.md § 7

REMINDER
# 33차 #8: «대상 확정 4갈래» 는 키트 작업 대상 고르기 — 전파 대상에서는 대상 = 이 프로젝트 하나 (한 줄로 대신)
if [ -z "${H00_IS_TARGET:-}" ]; then
cat <<'REMINDER'
==============================
 [WARN] 대상 확정 0순위 (매 사용자 지시)
==============================
첫 응답 첫 줄 형식: 대상: <path> (kit/설정/target/글로벌) — 바로 진행 (틀리면 사용자가 정정 · 확인 기다리지 않음 D6).

4갈래 후보:
 1) C:\pjt\orchestration_v1\               (kit 자체 감사-룰-hook)
 2) C:\pjt\orchestration_v1\setup\templates\ (install 배포용 template)
 3) install 대상 실운영 프로젝트           (경로 물어봐 — "실운영/하드코딩 실측/재발 방지 헌장" 시)
 4) ~/.claude/                              (글로벌 설정)

★ 대상 확정 전 grep-Read-Edit-Bash 착수 = 룰 위반
★ 자동 판정 힌트:
   - "install a/b"-"배포"-"공통 kit"-"template"     -> 후보 2
   - "실운영"-"하드코딩 실측"-"헌장"-비즈니스 지표 -> 후보 3 (경로 확인)
   - "룰 21개"-"hook 40개"-"플러그인"-"kit 자체"    -> 후보 1
   - "settings"-"글로벌"-"~/.claude"                -> 후보 4

상세: .claude/rules/direction-first.md
      feedback_confirm_target_first.md

REMINDER
else
  echo "[대상] 작업 대상 = 이 프로젝트 하나 (키트의 대상 4갈래·키트 개선은 키트 저장소의 일)"
  echo
fi
cat <<'REMINDER'
==============================
 [WARN] 전수조사 5단계 의무 (사용자 지시 처리)
==============================
1. 전수조사  — 인접 시스템-전역까지 모든 위치 훑기
2. 분석      — md5sum/diff/본문으로 내용 검증 (파일명만 보고 단정 X)
3. 실행      — 발견한 문제를 코드로 수정
4. 확인      — smoke test/dry-run/로그 점검
5. 보고      — 표-목록으로 결과 + 남은 결정사항

상세: .claude/rules/failure-mode.md § 전수조사 위반 안티패턴

==============================
 [WARN] Zero-touch 자동화 원칙
==============================
- 사용자 액션 요구 금지 — 모든 셋업은 SessionStart hook 으로 자동
- 추천안이 있으면 묻지 말고 진행 · 묻는 일은 4가지만 (.claude/rules/complete-output.md):
    1) 되돌릴 수 없는 삭제  2) 돈이 나가는 일
    3) 진짜 비밀값·권한 확대·보안 검사 끄기  4) 운영 서버·운영 DB·다른 프로젝트 변경
- 그 외 진행 상황은 침묵 + 로그 (.claude/logs/, .claude/state/)

상세: .claude/rules/best-practices.md § Zero-touch 자동화

==============================
 [WARN] Template Kit 원칙 (공통 폴더 적용)
==============================
- orchestration_v1 은 다른 폴더에 install 로 배포되는 공통 kit
- ~/.claude/ 직접 수정 X -> setup/templates/ + setup/modules/03-settings.bat
- 다른 프로젝트 폴더 (등록된 전파 대상 전부) 직접 수정 X -> install 재배포
- 새 파일-기능마다 자문: "다른 머신-다른 사용자에서도 동작?"
                          "install 로 자동 배포?"
                          "사용자 액션 0개?"

상세: .claude/rules/best-practices.md § Template kit 원칙

==============================
 [WARN] 교재-강의 doc 작성 시 8섹션 + 다이어그램 품질 의무
==============================
- 각 챕터: 핵심 / 표 / 흐름 / 강점 / 약점 / 강추 / 우리시스템 매핑 / 점검
- 외국어 이미지 -> 한글 다이어그램으로 "대체" (영어+한글 X, 한글만)
- 다이어그램 = SVG/HTML 기반 + 화살표 + 흐름 (단순 박스/표 = 위반)
- 도구 우선순위: HTML/CSS+SVG (Playwright) > Mermaid > matplotlib
- 5살 청자 톤. 비유-일상 예시

==============================
 [WARN] 산출물 버전 접미사 금지 (-v2, -v3)
==============================
- docx/pptx/pdf 빌드 시 잠금 폴백으로 -v2 만들기 X
- 백업 + 덮어쓰기: original.docx.bak 만들고 original.docx 덮어쓰기
- 원본 잠겨있으면 사용자에게 알림 ("원본 닫아주세요")
- 버전은 사용자 명시 요청 시만

상세: .claude/rules/teaching-doc.md § 산출물 명명

==============================
 [WARN] 수정-빌드 후 자동 검증 후 보고
==============================
- "수정했습니다" 만 보고 X
- 검증 도구 자동 실행 -> PASS 확인 -> 보고
- FAIL -> 사용자 알리지 않고 자동 재수정 (max 3)
- 3회 후 FAIL -> 솔직히 보고 + 사용자 결정
- 검증: PNG=verify-image-fit / docx=verify-docx-structure / pptx=verify-ppt-overflow

==============================
 [WARN] 회피-딴말 금지
==============================
- 사용자 질문 빙빙 돌리지 마 — 직접 답 (yes/no/숫자) -> 부연 -> 행동
- "그건 그렇지만"-"여러 옵션이 있는데" = 회피
- 결함 지적 -> 시스템 자랑 = 위반

==============================
 [WARN] docx 구조 검증 (빈 페이지-중복 break)
==============================
- build-*-doc.py 후 verify-docx-structure.py 자동 발동 (hook-09)
- 빈 paragraph 5개+ 연속-중복 page_break 감지
- "빈 페이지 있네" 사용자 지적 후 fix = 전수조사 위반

==============================
 [WARN] Auto-Planner 자동 활성 (사용자 요청 받자마자)
==============================
- "해줘"-"고쳐줘"-결함 지적 받자마자 5단계 plan 생성
  1) 전수조사  2) 분석  3) 실행  4) 확인  5) 보고
- 작업 전 30+ rule 자가 점검
- 큰 작업-반복 패턴 = codex/gemini 위임
- 사용자가 매번 지시 기다림 X (Generative->Agentic 약점 보완)

skill: plugins/exec_orch/skills/auto-planner.md

==============================
 [WARN] 페이지 전체 콘텐츠 fit (H1+callout+이미지+표 합산)
==============================
- 이미지 비율만 X — 페이지의 모든 요소 height 합산
- 빈 여백-짤림-글씨 작음 = 같은 문제
- 빌더에 PageLayoutTracker (skill auto-layout-fit) 의무
- 사용자가 "여백 큰데"-"짤려" 한 후 fix = 전수조사 위반

상세: .claude/rules/teaching-doc.md § 페이지 콘텐츠 fit
       skill: plugins/exec_orch/skills/auto-layout-fit.md

==============================
 [WARN] 페이지 fit 검증 (docx - pptx - pdf 전체)
==============================
- 모든 산출물 (docx - pptx - pdf - html) 페이지 비율 측정 의무
- 산출물별 비율 (h/w):
    docx portrait 1.46 - landscape 0.69
    pptx 16:9 0.54 - 4:3 0.71
    pdf portrait 1.41 - landscape 0.71
- PNG viewport 비율 = 페이지 비율 (full_page=False + clip)
- 자동 검증: verify-image-fit.py + hook-09 (build/generate/render-* 트리거)

상세: .claude/rules/teaching-doc.md § 페이지 fit 검증

==============================
 [WARN] 하드 경로 금지 (cross-machine)
==============================
- 사용자명/Python버전/OS절대경로 박지 말 것
- 동적 검색: where python | tempfile.gettempdir() | %USERPROFILE%
- Task Scheduler 는 wrapper.bat 거쳐 동적 검색
- 검증 grep: C:\\Users\\[a-z]+ / /home/[a-z]+ / Python3[0-9]+

상세: .claude/rules/best-practices.md § 하드 경로 금지

==============================
 [WARN] 오염 파일 자동 정리 (SessionStart hook)
==============================
- nul / NUL (Windows redirect 잔재) — 즉시
- nested .claude/.claude/ — 즉시
- 3일+ *.bak / *.tmp / *.orig / *.swp / *~
- 2달력월+ .claude/logs/*.log (승인-감사-원장-복구 로그 제외)
- 30일+ .claude/tasks/done/*
- 7일+ ~/.claude/projects/*/tool-results/*
- 빈 .claude/tasks/{done,locks} 디렉토리

스크립트: .claude/scripts/cleanup-pollution.sh (매 세션 자동 실행)
금기: bash 환경에 `2>nul` 사용 X -> `2>/dev/null` 사용
PROJECT_ROOT 계산: 위치별 ../.. 깊이 주의

상세: .claude/rules/cleanup-policy.md
REMINDER

exit 0
