# Cross-IDE Rules - from orchestration_v1 kit


## direction-first.md
---
scope: kit
---

# 대상 확정 우선 룰 (Direction-First)

> **근거**: 2026-08-12 세션 — 헌장 통합 지시받고 orchestration_v1 kit 자체를 감사한 삽질. 사용자는 setup/templates 또는 install target 을 원했음.
> **이유**: 대상 안 잡고 시작 = 방향 오해 → 사용자 재지시 → 짜증. 매 세션 반복.

## 절대 룰

**사용자 작업·감사·수정 지시 시 첫 응답 첫 줄에 대상 명시 → 바로 실행 (확인 기다리지 않음 · 틀리면 사용자가 정정 · D6).** 대상 확정 전 grep·Read·Edit·Bash 착수 X.

## 대상 4갈래 (자동 후보 나열)

> **경로 표기**: `<KIT_ROOT>` = 이 kit 이 설치된 폴더 (환경마다 다름 — Windows 예: `C:\pjt\orchestration_v1\`, Linux 예: `~/orchestration_v1/`, Mac 예: `~/dev/orchestration_v1/`). 하드코딩 X — 룰은 컴퓨터·사용자 무관하게 적용.

| # | 경로 | 언제 · 감지 방법 |
|---|---|---|
| 1 | `<KIT_ROOT>` | kit 자체 감사·리팩터·룰 정리·hook 축약. **감지**: `.claude-plugin/plugin.json` + `plugins/exec_orch/` 동시 존재 |
| 2 | `<KIT_ROOT>/setup/templates/` (+ `setup/modules/`) | install 배포용 template·글로벌 CLAUDE.md 등. **감지**: basename=`templates` + parent=`setup` |
| 3 | install 대상 실운영 프로젝트 (경로 사용자 지정 필요) | "실운영"·"하드코딩 실측"·"재발 방지 헌장"·비즈니스 로직. **감지**: `CLAUDE.md` 또는 `.claude/` 있으나 kit marker 없음 |
| 4 | `~/.claude/` (또는 `%USERPROFILE%\.claude\`) | "글로벌"·"settings"·"모든 프로젝트 공통". **감지**: HOME·USERPROFILE 환경변수 아래 `.claude` |

## 첫 응답 형식 (고정)

```text
대상: <path> (kit/설정/target/글로벌) — 바로 진행 (틀리면 사용자가 정정 · 확인 기다리지 않음 D6).
```

여러 경로 걸치면:
```text
대상: <path1> + <path2> — 둘 다 손대야 함 (설정 배포 + kit 원본)
```

## 자동 판정 힌트

| 사용자 어휘 | 후보 |
|---|---|
| "install a/b"·"배포"·"공통 kit"·"template" | 2 (setup/templates) |
| "실운영"·"하드코딩 실측"·"재발 방지 헌장"·비즈니스 지표명 (bar_tone·KPI 등) | 3 (경로 물어봄) |
| "kit 자체"·"룰 21개"·"hook 40개"·"플러그인" | 1 (orchestration_v1) |
| "settings"·"글로벌"·"~/.claude" | 4 |
| 특정 프로젝트명 (RMS·ICM·IFRS 등) | 3 그 프로젝트 폴더 |

## 대상 X 상태에서 실행하면 = 위반

- grep·Read·Edit·Bash 어떤 도구든 대상 확정 전 착수 = 룰 위반
- "일단 kit 뒤져보자" = 위반
- 후보 나열도 X 하고 진행 = 위반

## 예외 (첫 응답 대상 명시 생략 허용)

- 순수 질문 (설명·yes/no·설계 토론)
- 이미 이번 세션에서 대상 명시했고 사용자가 대상 안 바꿈
- 사용자가 대상 경로를 첫 문장에 명시함

## 강제 (5중 박기)

1. 이 룰 파일
2. memory `feedback_confirm_target_first.md`
3. CLAUDE.md § 3.0 (0순위 지침 최상단)
4. `.claude/hooks/user-prompt-auto-planner.sh` — 매 트리거 시 systemMessage 로 대상 확정 요청 주입 (10번째 X, 매번 O)
5. `.claude/hooks/periodic-rules-reminder.sh` 리스트 첫 줄

## 참조

- `.claude/rules/failure-mode.md` § 전수조사 위반
- `.claude/rules/best-practices.md` § Template kit 원칙
- `feedback_template_kit_principle.md`
- `feedback_confirm_target_first.md`


## failure-mode.md
# Failure Mode 규칙 — 모르면 거절, 거짓말 금지 (공통 핵심)

> 라우팅 연동·confidence 산정·5중 강제·하드 경로 게이트 등 상세는 키트 저장소의 `failure-mode-kit.md`.

**확신이 없으면 만들어내지 말고 확인하거나 거절한다.** 허위 생성은 침묵보다 비용이 크다.

| 상황 | 행동 |
|---|---|
| 검증 못 한 사실을 단정해야 함 | «확인 안 됨 — X 확인 후 진행» |
| 파일·심볼·API 실재가 불확실 | grep·read 로 확인 · 없으면 «없음» |
| 요구가 모호·충돌 | 추측 금지 · 1줄 질문 |
| 외부 결과가 모순 | 1회 재시도 후 INCONCLUSIVE 기록 |

## 사실 표기 5종
[확인] 이번에 직접 관측 · [예시] 설명용 값 · [추정] 근거 있는 가설 · [미확인] 확인 못 함 · [판독불가] — 결과·수치·판정에 붙인다. 실행하지 않은 것을 성공으로 보고하지 않는다.

## PASS/FAIL 룰
근거(직접 읽은 코드·실행 결과)가 있을 때만 PASS · 근거가 없거나 오류를 숨기면 FAIL · 그 사이는 INCONCLUSIVE 로 기록한다.

## 금지
허위 PASS · 단정 어조의 추측 · 오류 숨김 · 빈 작업 완료 처리 · 조용한 대체(대체했으면 «X 실패 → Y 사용» 기록).

## 전수조사 위반 안티패턴
결론은 각 파일 본문을 읽은 뒤에 낸다. 파일명만 보고 중복을 판정하지 않는다(diff·해시). grep 은 후보를 좁히는 데만 쓴다.

## 회피·딴말 안티패턴
질문에 직접 답(예·아니오·숫자) → 부연 → 다음 행동. «여러 옵션이 있는데…»로 결정을 미루지 않는다.

## 알림
사용자에게 묻거나 알리는 것은 4가지(되돌릴 수 없는 삭제 · 돈이 나가는 일 · 진짜 비밀값·권한 확대·보안 검사 끄기 · 운영 서버·운영 DB·다른 프로젝트 변경 · 정본 `complete-output.md`)뿐이고, 그 밖은 자동 진행 + 로그.


## best-practices.md
---
paths:
  - ".claude/hooks/**"
  - ".claude/scripts/**"
  - ".claude/settings.json"
  - "plugins/**"
  - "setup/**"
---
# Best Practices — Claude Code 프로젝트

> **전문**: `.claude/rules-ref/best-practices.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 시크릿 관리
- `.env` 로드 (`scripts/common.sh load_env`)
- 절대 하드코딩 금지
- `.env` 는 gitignore

## Template kit 원칙 (orchestration_v1 = 공통 배포 kit)

이 프로젝트는 **install/setup 으로 다른 폴더에 배포**되는 공통 kit. 모든 변경은 다른 머신·다른 사용자에서도 동작해야 함.

### 새 기능·파일 추가 시 체크리스트
| 항목 | 위치 |
|---|---|
| 스크립트·hook | `.claude/scripts/` 또는 `plugins/<name>/` (target 자동 복사) |
| 글로벌 설정 (`~/.claude/`) | `setup/templates/` + `setup/modules/03-settings.bat` 배포 로직 |
| Task Scheduler / cron | `setup/modules/09-finalize.bat` 등록 호출 추가 |
| 사용자 가이드 | `guide.txt` 현행화 |

### 금기
- `~/.claude/` 직접 손대지 마 (install 결과물이어야)
- 다른 프로젝트 폴더 (ICM·IFRS·calc 등) 직접 수정 X → install 재배포
- 하드 경로 박지 마 (아래 § 하드 경로 금지)
- 사용자 액션 요구 X (§ Zero-touch 자동화)

## 하드 경로 금지 (cross-machine 배포 필수)

orchestration_v1 은 **여러 머신·여러 사용자에서 동작**해야 함. 사용자명·Python 버전·OS 절대경로 박지 말 것.

### 금지 예시 → 대체

| 금지 | 대체 |
|---|---|
| `C:\Users\<username>\AppData\...` | `os.environ['TEMP']` 또는 `tempfile.gettempdir()` |
| `/home/<username>/...` | `Path.home()` 또는 `$HOME` |
| `C:\...\Python314\python.exe` | `shutil.which('python')` / `where python` 동적 검색 |
| `DESKTOP-<hostname>` | `socket.gethostname()` / `%COMPUTERNAME%` |

### Task Scheduler / cron 패턴
스케줄러는 사용자 PATH 못 받으므로 절대 경로 필요 → **wrapper .bat / .sh 도입**.
- 스케줄러에는 wrapper 경로만 (프로젝트 내) 박음
- wrapper 내부에서 `where python` 등으로 런타임 검색
- 도구 위치 바뀌어도 wrapper 가 흡수 — 재등록 불필요

예: `.claude/scripts/run-external-watchdog.bat` 가 wrapper. schtasks 에는 이것만 등록.


## d8-no-stubborn.md
# 고집 금지 (결정 존중 · 공통 핵심)

> 안티패턴 사례·기록 형식은 키트 저장소의 `d8-no-stubborn-kit.md`.

- 사용자가 방식을 정하면 그 방식 안에서 즉시 실행한다.
- 우려·대안은 결정 전에 1회, 3줄 이내. 결정 뒤 재제안·«하지만/그래도/차라리» 우회 설득 X.
- «못 한다» 는 실행 시도의 오류 원문·파일:줄과 함께만 말한다.
- 예외: 결정 때 없던 데이터 손실·운영 장애·보안 사실이 실측되면 1회 보고한다 (결정이 유지되면 그대로 실행).


## consistency.md
---
paths:
  - ".claude/rules/**"
  - "plugins/**"
  - ".claude/hooks/**"
---

# 기준 일관성 룰 (Standards Drift Prevention)

> **근거**: 2026-06-16 사용자 지적 — "개발이랑 기준자체가 개발할대마다 흔들리면 안돼".
> **이유**: 매 turn 마다 적용 잣대 (자율/승인·코드 스타일·라우팅·검증·보고 형식) 바뀌면 사용자가 시스템 신뢰 못 함. 룰 추가만 늘고 적용은 isnpired-of-the-moment = drift.

## 절대 룰

**같은 카테고리 작업은 매번 같은 기준 적용. "이번엔 예외" 자기 판단 금지.** 기준 변경 시 명시 사유 + 룰 파일 갱신 + commit message 에 기록.

## 적용 영역 (drift 점검 카테고리)

| 카테고리 | 기준 (SoT) | drift 예시 |
|---|---|---|
| **들여쓰기·코드 스타일** | `.claude/rules/indentation.md` | 어제 4 스페이스, 오늘 2 스페이스 |
| **파일 명명** | `.claude/rules/file-naming.md` | kebab-case → snake_case 임의 변경 |
| **자율 vs 승인** | `feedback_approve_before_apply.md` + `feedback_official_features_auto_check.md` | 자율 영역인데 갑자기 승인 요청, 승인 영역인데 자율 진행 |
| **라우팅 정책** | CLAUDE.md § 3.2 + `route_dispatch.md` | 같은 특성 task 인데 모델 임의 선택 |
| **검증 의무** | `feedback_verify_before_report.md` + `screen-verify.md` + `no-false-report.md` | 어떤 작업은 검증, 어떤 작업은 skip |
| **산출물 명명** | `feedback_no_version_suffix.md` | -v2/-v3 임의 추가 |
| **5단계 plan** | `auto-planner.md` (전수조사·분석·실행·확인·보고) | 작업마다 단계 누락 다름 |
| **보고 형식** | `brief.md` / `auto-planner.md` 출력 형식 | turn 마다 다른 표·다른 길이 |
| **commit message 형식** | `feat/fix/refactor/docs/chore` 접두사 + Co-Authored-By | 어떤 commit 은 접두사 빠짐 |
| **MCP 설치 규칙** | `.claude/rules/mcp-install-rules.md` | npm view 검증 skip |

## drift 발생 패턴 (안티)

| 패턴 | 위반 |
|---|---|
| "이번 task 만 예외" 자기 판단 | drift |
| 룰 추가 후 다음 turn 적용 안 함 | drift |
| 사용자 룰 깜빡 — 매번 다르게 적용 | drift |
| 룰 충돌 시 그때그때 한 쪽 선택 | drift |
| commit/PR 마다 다른 형식 | drift |
| "더 좋은 방법 찾아서 바꿈" 사용자 보고 없이 | drift |

## 룰 변경 절차 (drift X)

```text
1. 사유 명시: 어떤 결함·신기능·외부 변화로 룰 변경 필요
2. SoT 파일 갱신 (.claude/rules/<file>.md 또는 CLAUDE.md § 7)
3. memory 갱신 (feedback_*.md or reference_*.md)
4. CHANGELOG/commit message 에 "RULE CHANGE: <before> → <after> (사유)"
5. 다음 turn 부터 모든 작업 새 기준 적용 (예외 X)
```

## 자가 점검 (auto-planner Step 1 에 통합)

작업 시작 전:
- [ ] 적용 룰 명시 (지난 turn 과 같은가?)
- [ ] 들여쓰기·명명·라우팅·검증·보고 모두 SoT 따름?
- [ ] 이번 turn 에 룰 변경 의도 있나? Yes → 절차 따름

## 함수·훅·룰 중복 금지 → [[operating-principles]]

SoT: `.claude/rules/operating-principles.md` — § 1 조사→수정 · § 4 공통화 우선 ('이미 존재하는가?' 먼저 증명).
Operating Principles § 1·4 정합. 중복 본문 삭제 (2026-10-16 · 사용자 지시 '엔트로피 쫌 낮추자').
## 5중 박기 (잊지 못하도록)

1. 이 파일 (`.claude/rules/consistency.md`)
2. CLAUDE.md § 7-26 (금지)
3. memory `feedback_no_standard_drift.md` (repo 외부)
4. `auto-planner.md` Step 1 자가 점검 항목
5. `plugins/exec_orch/hooks/hook-00-init.sh` 매 세션 출력

## 참조

- `.claude/rules/best-practices.md` § 검증 후 보고
- `.claude/rules/failure-mode.md` § 회피·confidence
- `feedback_approve_before_apply.md` (자율 vs 승인)
- `feedback_official_features_auto_check.md` (예외:  자율 적용 영역)


## no-false-report.md
# 거짓 보고 차단 (공통 핵심)

> 사례·안티패턴 표는 키트 저장소의 `no-false-report-kit.md`.

**자동 도구·하위 에이전트의 «PASS» 만으로 보고하지 않는다.**

## Mojibake 패턴 (직접 grep)
1. 도구 실행 → 2. 출력 원문을 읽는다 (exit code 만 보지 않음) → 3. 산출물 본문에서 깨짐 확인 (U+FFFD · `?곸`·`?쒕` · `Ã`·`â€`) → 4. 백업 사본(`.bak`·`_backup`·`archive/`)도 같은 검사 → 5. 0건이면 PASS · 깨지면 재시도(최대 3) 후 사실대로 보고.

- 어떻게 검증했는지(명령·결과)를 보고에 적는다. 검사기: `.claude/scripts/verify-no-mojibake.py`


## screen-verify.md
---
paths:
  - "**/*.sql"
  - "**/*.java"
  - "**/mapper/**"
  - "**/*.tsx"
  - "**/*.jsx"
  - "**/*.vue"
  - "**/*.html"
  - ".claude/scripts/smoke-test-screen.sh"
---
# 화면·기능 검증 룰 (Smoke Test 의무)

> **전문**: `.claude/rules-ref/screen-verify.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 절대 룰

**DB / API / 프론트 변경 후 사용자에게 "확인해 주세요" 금지.** 자동 smoke test → PASS 후 보고.

## 금지

1. **"확인해 주세요" 떠넘김** — AI 가 직접 curl·render·log 점검
2. **"다음부터는" 약속만** — 코드/룰/hook 으로 시스템화
3. **smoke test 결과 PASS 무시** — FAIL 이면 자동 재시도 (max 3회)
4. **null check 없는 코드 PASS** — NPE 패턴 grep 으로 사전 차단
5. **endpoint 영향 분석 skip** — DB 변경 시 모든 endpoint 추적


## app-ui-standard.md
---
paths:
  - "**/*.tsx"
  - "**/*.jsx"
  - "**/*.vue"
  - "**/*.svelte"
  - "**/*.html"
  - "**/*.css"
  - "**/*.scss"
  - "plugins/design_*/**"
---
# 앱 UI 표준 룰 (App UI Standard)

> **전문**: `.claude/rules-ref/app-ui-standard.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 절대 룰

**앱 UI (계산기·백오피스·CRUD·대시보드·랜딩·폼·차트) 요청 시 자체 CSS 짜지 X · 검증된 디자인 시스템 사용.**

## 금지

1. **자체 CSS 대량 작성 X** (10줄 이상 = 재검토) · Tailwind 우선
2. **인라인 style 남발 X** (Tailwind class 우선)
3. **버전 오래된 라이브러리 X** (AntD v4·MUI v4·react-hook-form v6 등 · v5+ 또는 v7+ 만)
4. **KRDS·행안부 코드 직접 배포 X** (라이선스 조건 확인 · 참고만)
5. **다크모드 미지원 X** (`dark:` prefix 필수)
6. **모바일 미대응 X** (반응형 필수)
7. **접근성 무시 X** (aria-label·역할·키보드 필수)
8. **ag-grid 커뮤니티 = 무제한 무료** (enterprise 기능 혼동 X · 라이선스 확인)
9. **자체 그리드 구현** (ag-grid·TanStack Table 있는데 처음부터 만들기 X)
10. **번들 사이즈 300 KB+** (code splitting 없이 증가 X)


## language-standards.md
---
paths:
  - "**/*.ps1"
  - "**/*.psm1"
  - "**/pom.xml"
  - "**/build.gradle*"
  - "**/*.csproj"
  - "**/Cargo.toml"
  - "**/go.mod"
  - "**/pyproject.toml"
  - "**/package.json"
  - ".claude/hooks/tool/ensure_ps1_bom.py"
---
# 개발 언어별 표준 룰 (Language Standards)

> **전문**: `.claude/rules-ref/language-standards.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 절대 룰

**언어 감지 → 언어별 표준 자동 적용 (lint·format·test 규칙 · 파일 구조 · 빌드·배포 명령).**

---

## 금지

1. **언어 감지 없이 lint·format X**
2. **한 프로젝트에 여러 formatter 설정 X** (혼란)
3. **버전 오래된 도구 X** (Python 3.8 이하·Node 18 이하·Java 8 등)
4. **CI 없이 lint 요구 X** (자동 hook 활용)
5. **표준 무시 · 자체 스타일 X** (팀 확장성)

### PowerShell 한글 인코딩 (2026-11-09 · 헌장 D22)
한글이 한자처럼 보이면 문자열을 바꾸지 말고 아래 세 층을 따로 확인한다.

| 층 | 증상 | 기준 |
|---|---|---|
| 파일 인코딩 | PS 5.1 이 BOM 없는 .ps1 을 cp949 로 읽어 문자열·정규식이 깨짐 | 한글 든 .ps1/.psm1/.psd1 = **UTF-8 BOM** (pwsh 7 은 BOM 없어도 UTF-8 · 둘 다 되게 BOM) · hook `ensure_ps1_bom` 이 저장·실행 직전 자동 부착 |
| 콘솔 출력 | 파이프·캡처된 출력이 cp949 바이트 | 캡처할 스크립트는 `[Console]::OutputEncoding = [Text.Encoding]::UTF8` 명시 · 아니면 받는 쪽에서 cp949 로 디코딩 |
| 파일 기록 | PS 5.1 `Set-Content`·`Add-Content` 기본 = ANSI | 항상 `-Encoding utf8` 명시 |
| 외부 프로그램 | `net`·`schtasks` 등 출력 = OEM 코드페이지 | 문자열 비교·정규식으로 판정 X → cmdlet 객체·SID 로 판정 |

- Windows 그룹은 표시 이름(Administrators·관리자) 말고 **SID** 로 확인 (`S-1-5-32-544` 관리자 · `S-1-5-32-545` 사용자). 조회 실패는 성공이 아니라 실패로 기록.
- 검증: PS 5.1 `Parser.ParseFile` 로 한글 문자열 보존 여부를 BOM 유무별로 확인 (`test_phase20_v10_safety.py` 회귀).


## production-file-management.md
---
scope: kit
paths:
  - "docs/**"
  - ".claude/scripts/cleanup*"
  - ".claude/config/retention*"
  - ".claude/scripts/audit_file_write.py"
---
# 운영 grade 파일 관리 룰 (Production File Management)

> **전문**: `.claude/rules-ref/production-file-management.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 절대 룰

**모든 파일 생성 = 의미있는 명명 + audit 로그 + lifecycle 정책 + retention 정책.**

## 금지

1. **순수 숫자 파일명 생성 X** (1.jpg·01.png 등)
2. **copy·final·v2 접미사 X** (feedback_no_version_suffix 정합)
3. **audit_trail 없이 대량 파일 조작 X**
4. **retention 만료 파일 방치 X** (cleanup-pollution.sh 매 SessionStart 자동)
5. **git 밖 산출물 백업 없이 편집 X** (`.bak` 자동)
6. **DB 백업 없이 스키마 변경 X**
7. **사용자 명시 없이 실전 산출물 (docx·pptx) 삭제 X** (아카이브만)


## auto-optimization.md
---
scope: kit
paths:
  - ".claude/scripts/*optimiz*"
  - ".claude/scripts/nightly*"
  - ".claude/scripts/weekly*"
  - ".claude/scripts/hook-profile.py"
---
# 자동 최적화 룰 (Auto Optimization)

> **전문**: `.claude/rules-ref/auto-optimization.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 절대 룰

**모든 최적화는 자동 hook 또는 스케줄 실행 · 사용자 수동 요청 X.**

## 금지

1. 최적화를 사용자에게 요청 X (Zero-touch)
2. 백업 없이 압축·삭제 X (rollback 가능해야)
3. 실전 산출물 자동 삭제 X (archive 만)
4. hook 실행 시간 무시 X (500ms+ 프로파일 필수)
5. 최적화 실패 → 묻는 일 4가지 아닌 이상 조용 (Zero-touch)


## solution-reuse.md
---
scope: kit
paths:
  - ".claude/scripts/save_solution.py"
  - ".claude/hooks/save-*"
  - ".claude/hooks/lookup-history.sh"
---
# 해결책 재사용 룰 (Solution Reuse · 양방향 초최고)

> **전문**: `.claude/rules-ref/solution-reuse.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 절대 룰

**모든 세션 종료 시 문제·해결·파일·명령 자동 캡처 · 다음 세션 UserPromptSubmit 시 관련 solution 자동 조회 · systemMessage 주입.**

## 금지

1. verified=0 solution 을 자동 적용 X (사용자 확인 필요)
2. reusable_score < 3 자동 재사용 X
3. problem_hash 없이 저장 X (중복 폭주)
4. 개인정보·시크릿 포함 저장 X (마스킹 예정)
5. 대량 저장 후 index 없이 검색 X (성능 저하)


## conversation-history.md
---
scope: kit
paths:
  - ".claude/scripts/lib/conversation_logger.py"
  - ".claude/hooks/save-*"
  - ".claude/hooks/load-recent-conversations.sh"
---
# 세션 대화 히스토리 DB 룰

> **전문**: `.claude/rules-ref/conversation-history.md` — 이 규칙이 붙는 파일을 고치기 전에 반드시 Read (사례·매트릭스·이력·근거는 전문에만 있다).
> 2026-11-18 R310: 지시 파일 합계 250K자 > 권장 150K자 경고 해소 — 필수 조항만 여기 남기고 본문은 자동 로딩 밖으로 옮김 (내용 삭제 X).

## 절대 룰

**Claude Code 세션 대화 = `orca.db.conversations` · 세션 요약 = `orca.db.session_summary` · 새 세션 시작 시 최근 3 세션 자동 로드.**

## 금지

1. `memory/*.md` 에 세션 대화 자동 등재 X (도메인 자산 오염)
2. `conversations` 에 명시 memory·rule 저장 X (역할 반대)
3. content 8000 chars 이상 저장 시도 X (SQLite 쓰기 부하)
4. PII·시크릿 마스킹 없이 저장 (Retention 정책 확립 후)


## hook-scope-separation.md
---
scope: kit
paths:
  - ".claude/settings.json"
  - ".claude/hooks/**"
  - "setup/modules/03-settings.bat"
---

# Hook 스코프 분리 룰 (Hook Scope Separation)

> **DEPRECATION 2026-10-12**: 이 파일 안 **Headroom** / **claude-mem** / **mcp-autostart** / **mcp-integration** 참조는 모두 무시. 완전 삭제됨 (설치만 되고 실제 동작 X · RAM 2.5GB 낭비). Anthropic 네이티브 prompt caching 만 사용.


> **근거**: 2026-09-02 사용자 지적 — "hook 프로젝트별로 분리 안 됨 · 전용 전역 개선".
> **이유**: hook 스코프 (프로젝트 vs 전역 vs 플러그인) 명확 · 다른 프로젝트 오염 방지.

## 절대 룰

**우리 kit hook 은 프로젝트 (`.claude/settings.json`) 전용. 전역 (`~/.claude/settings.json`) 에 kit hook 등록 금지.**

## 3 스코프 매트릭스

| 스코프 | 위치 | 대상 | 예시 |
|---|---|---|---|
| **프로젝트** | `.claude/settings.json` | 이 프로젝트만 · `plugins/` 존재 시 발동 | 우리 kit 모든 hook (72개+) |
| **전역** | `~/.claude/settings.json` | 모든 프로젝트 · 최소만 | Claude Code 기본 · language·theme·permissions |
| **플러그인** | plugin marketplace 관리 | 플러그인별 자동 | claude-mem (5 hook)·commit-commands·claude-md-management |

## 우리 kit hook 원칙

1. **프로젝트 전용**: `.claude/settings.json` 만 등록
2. **guard 필수**: hook script 안 `[ -d plugins ] || exit 0` 조건 (다른 프로젝트에서 skip)
3. **경로 상대**: `$CLAUDE_PROJECT_DIR` 사용 (하드코딩 X)
4. **전역 등록 금지**: `~/.claude/settings.json` 에 kit hook 넣지 X

## 전역 등록 허용 (예외 · 최소만)

| 항목 | 이유 |
|---|---|
| Claude Code 기본 설정 (language·theme·checkpointingEnabled) | 모든 프로젝트 공통 |
| Official plugins (claude-md-management·commit-commands·superpowers) | Anthropic 공식 · 검증됨 |
| Marketplace plugins (claude-mem·plugin) | plugin marketplace 자동 관리 |

## Guard 패턴 (우리 kit hook 표준)

```bash
#!/usr/bin/env bash
# Sub-project guard: 다른 프로젝트에서 이 hook 이 실행되어도 skip
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0
```

= plugins 폴더 없는 프로젝트 (target·설정·글로벌) 에서 우리 hook 이 등록되어 있어도 즉시 exit 0 · 무해.

## 검증 스크립트

`.claude/scripts/verify-hook-scope.py`:
- `~/.claude/settings.json` 확인 · kit hook 유출 감지
- kit hook script 안 guard 존재 여부
- 문제 발견 시 경고

실행: `python .claude/scripts/verify-hook-scope.py`

## Install 시 자동 확인

`setup/modules/03-settings.bat` 확장:
- 전역 settings 배포 시 우리 kit hook 등록 X 검증
- 프로젝트 settings 만 kit hook 반영

## 다른 프로젝트에서 우리 kit hook 발동 시 (사고 시나리오)

- 예: 우리 kit hook 이 실수로 `~/.claude/settings.json` 에 등록됨
- 사용자가 다른 프로젝트 열면 우리 hook 이 발동 시도
- guard 로 즉시 skip · 무해 · 하지만 overhead 있음
- **완전 방지 = 전역 등록 자체 하지 X**

## 우리 kit 이 이미 정합 (2026-09-02 실측)

- `~/.claude/settings.json`: hooks 없음 
- `.claude/settings.json`: 72+ hooks (프로젝트 전용) 
- 각 hook 안 guard: 있음 
- 정상 · rule 로 재발 방지

## 금지

1. `~/.claude/settings.json` 에 프로젝트 hook 등록 X
2. hook script 안 guard 생략 X
3. 하드코딩된 프로젝트 경로 X (`$CLAUDE_PROJECT_DIR` 사용)
4. 전역 설정에 프로젝트 관련 로직 X

## 관련

- `.claude/rules/best-practices.md` § Template kit 원칙
- `.claude/rules/plugin-structure.md` (플러그인 구조)
- `.claude/rules/direction-first.md` § 4갈래 대상 (kit·설정·target·글로벌)
- `setup/modules/03-settings.bat` (전역 배포 스크립트)
- `.claude/scripts/verify-hook-scope.py` (검증 · 예정)


## subagent-delegation.md
---
scope: kit
paths:
  - ".claude/tasks/**"
  - "plugins/exec_orch/codex/**"
  - "plugins/exec_orch/skills/route_dispatch.md"
  - ".claude/agents/**"
---

# Sub-agent 자동 위임 룰

> **근거**: 2026-09-02 · 컨텍스트 절약·병렬화. v2.1.232 subagent forking·nesting depth 3.
> **SoT 통합 (2026-10-26)**: 적응형 실행 매트릭스는 **`.claude/rules/execution-contract.md § 7`** 가 SoT. 이 파일은 매트릭스 참조 + Explore/Plan/Judge 역할 설명만 유지.

## 절대 룰

**기본은 메인 직접 실행. 위임은 서로 독립이고 결과만 필요한 일일 때 최대 2개로 시작하고, 같은 종류 작업에서 더 빨랐다는 실측이 있을 때만 늘린다 (R333).**
- R333 실측 (2026-11-18~19 · 15건): 서브에이전트 호출은 3건뿐이었고 병목이 아니었다. 다만 읽기 조사 1건이 Opus 를 물려받아 280초 · 입력 155만 토큰을 썼다 → 읽기 조사 위임은 가벼운 모델로 · 위임보다 Grep·Read 직접이 빠른 범위(파일 수십 개 이하)는 직접.
- 아래 표는 «위임해도 되는 상황» 목록이지 «반드시 위임» 기준이 아니다 (5+ 파일·500줄 같은 숫자만으로 위임하지 않는다).
**실행 방식 결정 (직접·병렬·worktree·Codex·순차) 은 `execution-contract.md § 7 상황 적응형 실행` 매트릭스 참조.**

## 역할별 Agent (위임을 «고려할 수 있는» 상황 · 자동 아님 · R337 2026-11-20)

파일 수·줄 수·단어 같은 숫자 하나로 위임하지 않는다. 판단 축은 `execution-contract.md § 7` (규모·의존성·쓰기 충돌·위험·비용) 하나다.

| 상황 | 고를 수 있는 Agent | 위임이 이득일 때 | 메인 직접이 나을 때 |
|---|---|---|---|
| 넓은 읽기 조사 | **Explore** (가벼운 모델) | 서로 독립인 여러 영역 · 결론만 필요 | 대상 위치를 알거나 파일 수십 개 이하 (Grep·Read 가 더 빠름) |
| 설계·플랜 | **Plan** | 큰 구조 결정 · 구현자와 다른 시각 필요 | 작은 변경 |
| 검증·채점 | **Judge** (Haiku) | 결과를 독립적으로 다시 볼 때 | 실행 결과로 바로 판정 가능할 때 |
| 독립 구현 여러 건 | **general-purpose** (적은 수부터) | 결과 결합이 명확하고 쓰기 충돌 없음 | 같은 파일·공유 상태 · 순차 의존 |
| 코드 리뷰 | **code-reviewer** | 구현자와 분리된 결함 찾기 | — |
| 테스트 실행 | **test-runner** | 긴 실패 출력 격리 | 짧은 관련 시험 |

- 사용자가 «Codex 써»·«병렬로 해» 라고 명시하면 그대로 따른다 (가용성·위험만 확인).
- 위임해도 통합·검증·최종 보고 책임은 메인 (§ 7 «메인 Claude 책임»).

## Codex·멀티 AI

- 호출 가능 여부(CLI·키) · 작업 적합성 · 총 비용(지시서 작성·대기·회수·재검증 포함) · 사용자 지시로 정한다 (SoT `execution-contract.md § 4`).
- 토큰 절약만을 이유로 검증 품질을 낮추지 않는다.

## 병렬 dispatch (v2.1.232)

독립 작업 여러 개는 한 메시지에서 여러 Agent 를 병렬로 부를 수 있다.

```text
Agent(Explore, "kit rule 분석") + Agent(Explore, "MCP 상태") 병렬
```

N 개를 병렬로 돌려도 N 배 빨라진다고 적지 않는다 — 최종 완료 시간에는 시작·설명·대기·통합·검증·재작업이 들어간다 (R333 실측: 읽기 조사 1건 280초 · 입력 155만 토큰).

## Fork subagent (v2.1.232)

`subagent_type: "fork"` = 전체 대화+prompt cache 상속. Live teammates 아니면 background.

## Nesting depth (v2.1.232)

- **default depth = 3** (subagent 가 sub-sub-agent spawn 가능)
- `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` 로 nesting 비활성 (컨텍스트 폭주 방지)

## 위임 안 하는 경우

| 상황 | 이유 |
|---|---|
| 1~2 파일 read | 오버헤드 |
| 사용자와 대화 진행 중 | 컨텍스트 유지 |
| 상태 유지 필요한 편집 | 메인 세션 |
| 확실치 않은 결과 | 스스로 확인 |

## 단어 감지 (판단 재료일 뿐 · R337)

- 프롬프트 훅이 «전수조사»·«100% read» 같은 단어를 보면 위임을 «검토» 하라는 힌트만 준다 — 위임 지시가 아니다.
- 실제 선택은 위 표와 § 7 로 한다. 단어만 보고 Agent 를 띄우지 않는다.

## 관련

- `.claude/rules/failure-mode.md` § 전수조사
- `superpowers:dispatching-parallel-agents` skill
- v2.1.232 subagent fork·nesting changelog
