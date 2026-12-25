# Q03 역할 정합화 재대조 + capability 지원 범위 확인표 (문서만 · 소스 변경 0)

- 요구 원문: `Q01_Q13_reclass_20261223.md` 31행 Q03 ②③ · 표 3 순서 4 (파일 이름은 그 문서가 정한 `…_20261223.md` 그대로 · 실제 실측은 12-24)
- 실측 시각: `date '+%m-%d %H:%M'` → `12-24 07:34` (시작) · `12-24 07:37` (마지막 확인)
- 기준: **로컬 작업본** (HEAD `b3f3dd23` + 미커밋 변경 · Q03 W0~W8 산출물 미커밋 포함) 과 **HEAD(커밋된 판)** 를 따로 셈
- 하지 않은 것: 코드·다른 문서 수정 0 · git add/commit/push 0 · 유료 호출 0 · 12-14 문서 원본 수정 0
- 표기: [확인] 이번에 직접 실행·읽음 · [추정] 근거 있는 가설 · [미확인] 확인 못 함
- 제외: 사업 Agent(사주·로또 등) 실제 로직 = 전파 대상 · designer 권한 결정 = 사용자 몫 (§ 5 에 현황만)

## 0. 결론 (먼저)

| 질문 | 답 | 근거 |
|---|---|---|
| «40개 = 원본 사본 40 → 고유 19» 가 맞나 | **HEAD(커밋된 판) 기준으로는 맞다** [확인] · **지금 작업본 기준으로는 틀리다** — 원본 사본 48 → 고유 27 [확인] | § 1 명령 A·B |
| 실제 로드 목록은 몇 개인가 | `agent_registry.load_agents()` = **40** (이름 중복 0) = `.md` 23 + 선언 파일 17 [확인] | § 1 명령 C |
| 주의 | 지금 «40» 이 두 가지 뜻으로 겹친다 — ① HEAD 의 원본 사본 40 (파일 수) ② 작업본의 실제 로드 40 (Agent 수). **서로 다른 집합이고 숫자만 같다** [확인]. 사용자 «40개» 가 어느 쪽인지는 12-23 시점 말이므로 ① 로 [추정] | § 2 |
| 12-14 «missing 13 = kit 밖» | **지금 작업본에서는 그대로 성립하지 않는다** — 13 중 5 는 kit 공통 역할로 로드됨 · 8 은 kit 에 선언만 있고 비활성(연결 필요) [확인] | § 4 |

## 1. 실제로 센 것 (명령 → 출력 요지)

모든 명령은 `C:\pjt\orchestration_v1` 에서 Git Bash 로 실행.

| # | 명령 (요지) | 출력 [확인] |
|---|---|---|
| A | `ls plugins/*/agents/*.md \| wc -l` · README 제외 · `basename \| sort -u \| wc -l` | 작업본: 파일 **49** · README 제외 **48** · 서로 다른 파일 이름 **27** |
| B | `git ls-files 'plugins/*/agents/*.md'` (README 제외) · 같은 방식 고유 · `git ls-files '.claude/agents/*.md' \| wc -l` | HEAD: 원본 사본 **40** · 고유 **19** · 배포본 **19** |
| C | `python -X utf8 -c "…import agent_registry as a; r=a.load_agents(); print(len(r)); print(len({x['name'] for x in r}))"` | **40** · 고유 이름 **40** |
| D | `ls .claude/agents/*.md \| wc -l` | 작업본 배포본 **27** |
| E | 파일 이름별 `md5sum plugins/*/agents/<이름>` 서로 다른 해시 수 · 배포본 해시와 비교 | 27 이름 전부 `distinct=1` · `deployed_match=1` (원본 사본끼리 불일치 0 · 원본↔배포 불일치 0) · 배포본에만 있는 파일 0 |
| F | `python -X utf8 .claude/scripts/lib/agent_registry.py roles` (꼬리) | `selectable_roles 32 · declared_only 19 · main 1 · selectable_agents 40 · manifest_errors []` |
| G | `yaml.safe_load(agent-manifest.yaml)['agents']` 길이 · `kind` 집계 | 사전 **52** 항목 · 전부 `kind: role` |
| H | `load_role_catalog()` 집계 | group: common 20 · domain 21 · extra 3 · roadmap 8 / activation: active 32 · main 1 · requires_binding 19 / surface: registry 44 · subagent 8 |
| I | HEAD 의 `.claude/agents/*.md` 19개 중 머리말에 `name:` 있는 파일 수 (`git show HEAD:<파일>` 앞 15줄) | **14** |
| J | `git cat-file -e HEAD:.claude/config/agent-manifest.yaml` | `fatal: path … exists on disk, but not in 'HEAD'` → 선언 파일은 **미커밋(추적 안 됨)** |
| K | `git status --short .claude/agents plugins/*/agents …` | `??` 8쌍 (backend·dba·devops·document·frontend·performance·qa·security 의 원본+배포) · `??` agent-manifest.yaml · architect 6파일 수정 · `agent_registry.py` 수정 |
| L | `pytest test_q03_role_contract · test_q03_registry_roles · test_q03_manifest_real · test_r793_plugin_dup_copies -q` | `67 passed in 4.27s` |

### 1.1 작업본 원본 사본 48 의 구성 [확인 · 명령 A 의 `uniq -c`]

| 파일 이름 | 사본 수 |
|---|---|
| agent-02-implementer | 9 |
| agent-04-architect | 5 |
| agent-06-designer | 4 |
| agent-01-team-lead · agent-03-reviewer · agent-05-monitor | 각 3 |
| 나머지 21개 이름 (judge·code-reviewer·test-runner·explorer·agent-example·backend·brainstorming-partner·coach·data-scientist·dba·devops·document·frontend·llm-architect·ml-engineer·performance·pm·python-pro·qa·security·typescript-pro) | 각 1 |

합: 9+5+4+3×3+21 = **48** · 고유 27 · 겹친 사본(같은 이름의 둘째 이후) 48−27 = **21**. HEAD 는 `??` 8개가 빠져 40 → 고유 19 · 겹친 사본은 똑같이 21.

### 1.2 실제 로드 40 의 구성 [확인 · 명령 C 의 이름·file 열]

| 출처 | 수 | 이름 |
|---|---|---|
| `.claude/agents/*.md` (머리말 `name` 있음) | 23 | judge · architect · monitor · designer · code-reviewer · test-runner · explorer · backend · brainstorming-partner · coach · data-scientist · dba · devops · document · frontend · llm-architect · ml-engineer · performance · pm · python-pro · qa · security · typescript-pro |
| 선언 파일 (`file` 값이 `<이름>.yaml` · `source: manifest:agent-manifest.yaml`) | 17 | implementer · audio · video · media · cleanup · ai-finops · orchestration · education · psychology · communication · cognitive-training · human-relations · global-language · technology-research · planner · uiux · publisher |

- 로더 근거: `.claude/scripts/lib/agent_registry.py:259-273` — `.md` 는 `name` 머리말 없으면 건너뜀(263-264행) · 그 뒤 `_manifest_agents` 를 덧붙임(272행).
- 배포본 27 중 **로드 안 되는 4개** [확인 · 각 파일 첫 줄이 `# AGENT-…` 제목 · 머리말 없음]: `agent-01-team-lead.md` · `agent-02-implementer.md` · `agent-03-reviewer.md` · `agent-example.md`.
- 로드된 40 중 역할(`roles`) 이 없는 것 5개 [확인]: test-runner · explorer · brainstorming-partner · python-pro · typescript-pro. 나머지 35개가 선택 가능 역할 32개를 채움 (reviewer = code-reviewer+judge · ai-rag = llm-architect+ml-engineer+data-scientist → 32+1+2 = 35).

## 2. 숫자 18 / 26 / 40 / 46 / 57 재대조

| 숫자 | 원래 뜻 (출처) | HEAD 기준 지금 | 작업본 기준 지금 | 판정 |
|---|---|---|---|---|
| **18** | 실제 역할 수 = 고유 19 − 템플릿(agent-example) 1 (`Q03_agent_inventory_20261213.md` § 1) | 19−1 = 18 [확인 · 명령 B] | 27−1 = **26** [확인 · 명령 A] | HEAD 에선 유지 · 작업본에선 26 으로 바뀜 (W5 생성 `.md` 8개) |
| **26** | 로드맵 확인 목록 역할 수 (`post-R375-roadmap.md:19` 에 나열된 이름 26개 [확인 · 이번에 셈]) · 12-13 판정 있음 5·부분 8·없음 13 | 변동 없음 (목록 자체) | 지금 대응: 활성 18 · 선언만(연결 필요) 8 → § 4 | 목록 수 26 은 그대로 · **작업본의 «파일 기준 역할 26» 과 숫자만 같고 다른 집합** [확인] |
| **40** | 사용자 «Agent 40개» · 재분류 문서 F9 = 원본 사본 40 → 고유 19 | 원본 사본 40 → 고유 19 **일치** [확인] | 원본 사본 48 → 고유 27 · 실제 로드 40 | § 0 주의 참조 |
| **46** | 과거 «46개» 기억 | — | — | **[미확인]** — 이번에도 출처 못 찾음(새로 검색하지 않음 · 12-13 검색 결과 재사용). 선언 파일 `pending_approval: role-name-check` («52개 표에서 빠진 이름 확인 · 46개 기억 대조») 가 승인 대기로 남아 있음 [확인 · agent-manifest.yaml:72-74] |
| **57** | 2026-10-27 감사 기록 = 그 시점 원본 38 + 배포 19 (파일 수 · 12-13 문서) | 같은 방식: 41(README 포함) + 19 = 60 [확인 · 명령 B] | 49 + 27 = **76** [확인 · 명령 A·D] | 57 자체의 그 시점 재계산은 이번에 다시 안 함 [미확인 · 12-13 문서 인용] · 역할 수가 아니라 파일 수라는 점은 같음 |
| 52 | 선언 파일 역할 항목 수 (요구 원문 «52항목») | 선언 파일 없음 (명령 J) | **52** [확인 · 명령 G·H] | 일치 |

## 3. 불일치 목록 [확인]

| # | 불일치 | 근거 | 성격 |
|---|---|---|---|
| D1 | 재분류 문서 F9 «원본 41파일 · 배포 19» ↔ 작업본 **49 · 27** | 명령 A·D·K | 틀린 것이 아니라 시점 차이 — W0~W8 이 만든 8쌍이 미커밋. 커밋되면 «40 → 19» 문장은 «48 → 27» 로 바뀌어야 함 |
| D2 | «40» 이 두 뜻 (HEAD 원본 사본 40 / 작업본 실제 로드 40) | § 0 · § 2 | 보고·문서에 쓸 때 «사본 40» «로드 40» 으로 구분 필요 |
| D3 | 배포본 27 ↔ `.md` 로드 23 (4개 미로드) | § 1.2 | team-lead 는 선언에서 `main`(선택 대상 아님) 으로 설명됨 [확인 · 카탈로그 reason] · reviewer 역할은 code-reviewer·judge 가 맡음 · agent-example 은 템플릿 |
| D4 | implementer 는 출처가 둘 — 배포본 `agent-02-implementer.md`(머리말 없음 · 미로드 · 사본 9) 와 선언 레코드 `implementer.yaml`(로드됨) | § 1.1 · § 1.2 | 로드되는 것은 선언 쪽뿐. 두 본문이 같은 내용인지 대조는 이번에 안 함 [미확인] |
| D5 | 12-13 «머리말 없음 7» ↔ 지금 4 | 명령 I(HEAD 14) · § 1.2 | monitor·designer 등록(25cfdba3 · HEAD 반영) + architect 머리말(작업본 미커밋) |
| D6 | 로드된 40 중 역할 없는 5개 | § 1.2 | 역할 카탈로그 52 와 연결 안 됨 — 흡수할지 그대로 둘지는 미정 (제안만 · 수정 안 함) |
| D7 | 선언 파일 전체가 미커밋 | 명령 J·K | 커밋 전에는 다른 PC·HEAD 판 로드 수가 다름. HEAD 판 로더를 실제로 돌리지는 않았음 → «HEAD 로드 수 14» 는 [추정] (머리말 있는 파일 14 에서) |
| D8 | 선언 `platform` 은 52 역할 중 **6개** 에만 있음 (implementer·frontend·backend·qa·performance·devops) · 6개의 단계 값·근거 문구가 서로 같음 | § 6 명령 | 근거가 역할별이 아니라 kit 공통 문구 (예: frontend 의 정적분석 근거도 «kit 회귀 게이트 pytest») |
| D9 | judge·code-reviewer 의 모델 값 `fable` — 별칭 추가는 `pending_approval: fable-alias` 승인 대기 | 명령 C 출력 · agent-manifest.yaml:60-62 | 현황만 |

원본 사본끼리·원본↔배포 내용 불일치는 **0** (명령 E · 시험 `test_r793_plugin_dup_copies` 통과 · 명령 L).

## 4. «missing 13 = kit 밖» 다시 대조 (12-14 문서는 고치지 않음)

12-14 `Q03_restore_dedupe_plan_20261214.md:125-135` 의 13개를 지금 작업본의 역할 카탈로그(명령 H 의 행별 출력)와 대조. 이름 대응은 영문 이름·specialties 로 맞춤 [추정 — 대응표가 저장소에 따로 있지는 않음].

| 12-14 «없음» | 지금 카탈로그 이름 | activation | 선택 가능 | 로드 | 판정 |
|---|---|---|---|---|---|
| 퍼블리셔 | publisher (roadmap) | active | 예 | 선언 로드 | kit 안 (공통) |
| 성능 | performance (common · subagent) | active | 예 | `.md` 로드 | kit 안 (공통) |
| 문서화 | document (common · subagent) | active | 예 | `.md` 로드 | kit 안 (공통) |
| 교육 | education (domain) | active | 예 | 선언 로드 | kit 안 (공통 템플릿) |
| 미디어 | media (common) | active | 예 | 선언 로드 | kit 안 (공통) |
| 사주 | saju | requires_binding | 아니오 | 안 됨 | 선언만 · 실제 로직 = 전파 대상 |
| 로또 | lotto | requires_binding | 아니오 | 안 됨 | 〃 |
| 쇼핑 | shopping | requires_binding | 아니오 | 안 됨 | 〃 |
| 자격증 | certification | requires_binding | 아니오 | 안 됨 | 〃 |
| 금융 | finance | requires_binding | 아니오 | 안 됨 | 〃 |
| 생활 | living | requires_binding | 아니오 | 안 됨 | 〃 |
| 인테리어 | interior | requires_binding | 아니오 | 안 됨 | 〃 |
| Physical AI | physical-ai | requires_binding | 아니오 | 안 됨 | 〃 |

- 정정 결과: «13개 전부 kit 밖» 은 **5개(퍼블리셔·성능·문서화·교육·미디어)에 대해 틀림** — 지금은 kit 공통 역할로 로드·선택됨 [확인 · 작업본 · 미커밋]. 나머지 **8개** 는 «kit 에 선언(역할 이름·계약 틀)은 있고 비활성 · 실제 로직은 각 프로젝트» 가 정확한 표현 [확인 · reason «비활성: 연결 필요»].
- 로드맵 26개 목록 전체로 보면: 활성 18 (PM→pmo · 사업/서비스 기획→planner · 아키텍트 · 개발→implementer · 프론트엔드 · 백엔드 · DB→dba · 디자인→designer · UI/UX→uiux · 퍼블리셔 · QA · 보안 · 성능 · 코드리뷰→reviewer · DevOps · 문서화 · 교육 · 미디어) + 선언만 8 = 26.
- 한계: «활성 = 선택·로드된다» 까지만 확인. 각 역할이 실제 작업을 받아 결과를 낸 실행 기록은 이번에 보지 않음 [미확인].

## 5. designer 현황 (결정은 사용자 몫 · 현황만)

- 로드됨 · 도구 = `Read, Write, Edit, Bash, Glob, Grep` [확인 · `.claude/agents/agent-06-designer.md:6` · 명령 C]. MCP 도구 없음.
- 선언 파일에 `pending_approval: designer-mcp` «designer 에 Canva·Figma MCP 도구 추가 (권한 확대)» = 승인 대기 [확인 · agent-manifest.yaml:57-59].
- 같은 묶음의 승인 대기: design-capture · external-publish · design-rubric (agent-manifest.yaml:63-71).

## 6. capability «지원 범위 확인표»

칸 값 = 지원 / 부분 / 환경 차단 / UNKNOWN. 근거 없는 칸은 UNKNOWN. «환경 차단» 은 **이 PC** 기준 (다른 PC 는 [미확인]).

이 표에 쓴 실측 [확인]:
- 역할 선택 실행: `agent_registry._select([], [], load_agents(), role=<이름>)` → `performance => performance` · `technology-research => technology-research` · `ios => None | 역할 없음: ios` · `android => None | 역할 없음: android` · `mobile => None | 역할 없음: mobile`
- 도구 유무 `command -v`: python·node·npm·java(jdk-1.8)·javac·git **있음** / dotnet·gradle·adb·emulator·sdkmanager·kotlinc·flutter·xcodebuild·xcrun·swift·docker **없음** · `ANDROID_HOME`·`ANDROID_SDK_ROOT` 없음 · `platform.system()` = `Windows 11 AMD64`
- `wsl -l -q` → 글자가 깨진 안내문 + `wsl.exe --install` 문구 (배포판 목록 없음) → WSL 배포판 미설치로 [추정]
- 선언 `platform` 값 (6 역할 공통): windows = design 지원 · static_analysis 지원 · build unknown · test 지원 · device unknown · deploy env_blocked / linux·macos = build·test·deploy unknown / ios·android = build·test·device unknown
- `toolchain` 을 읽는 코드: `agent_sdk.py:226-280` (모양 검사) · `agent_registry.py:248` (레코드에 옮김) 뿐 — `detect: dynamic` 을 실제 도구 탐지로 바꾸는 코드는 grep 0건

| 능력 | 역할 선언·선택 | 소스 분석·설계 | 빌드 | 시험 | 실기기 | 배포 |
|---|---|---|---|---|---|---|
| **공통 성능** | **지원** — 선언 `agent-manifest.yaml:1031-1053` (specialties perf.profile·compare·sql·memory·concurrency·llm_context) · 선택 실행 결과 performance · 배포본 `performance.md` 로드 | **부분** — 선언 근거는 있음(1076-1083행) · 전후 비교 계약 시험 통과(명령 L 67 passed 안 `test_q03_role_contract`) · 그러나 performance 역할이 실제 병목 작업을 받아 낸 결과는 [미확인] | UNKNOWN (선언 1084-1086행 unknown) | **부분** — Python 은 이번 pytest 실행으로 확인 · Java 는 JDK 1.8 만 있음 · .NET 은 `dotnet` 없음 → 그 스택은 환경 차단 | UNKNOWN | **환경 차단** (선언 env_blocked · 승인 계약 `execution-contract.md § 3`) |
| **기술 조사** | **지원** — 선언 `agent-manifest.yaml:2925-2941` (research.compare) · 선택 실행 결과 technology-research | **부분** — 엔진 `tech_discovery.py` 는 있음 (도메인 목록 85행에 mobile-desktop · 매니페스트 감지 673행에 build.gradle) · 그러나 역할 선언·지침(2965-2970행)에 `tech_discovery` 연결 문구 없음(grep 은 architect.md:17 만) · `_detect_project_signals`(151-166행)에 모바일 신호 없음 | (해당 없음) | UNKNOWN — 실제 조사 실행(`run_discovery` · 유료 모델 호출)은 이번에 안 함 | (해당 없음) | (해당 없음) — 채택·설치는 조사와 분리 (로드맵 129행) |
| **iOS** | **UNKNOWN — 역할 없음** (`역할 없음: ios` · 선언 52 역할에 ios/mobile 이름 없음 · 6 역할의 `platform.ios` 칸만 있음) | UNKNOWN — Swift/SwiftUI 분석 근거 0 (`.claude/agents`·`plugins/exec_orch/agents` 에 Swift·Xcode 낱말 grep 0건) | **환경 차단** — Windows · xcodebuild·xcrun·swift 없음 (선언 값은 unknown) | **환경 차단** — 같은 근거 | **환경 차단** — macOS·Xcode 없음 | UNKNOWN (서명·스토어 = 승인 사안 · 로드맵 130행) |
| **Android** | **UNKNOWN — 역할 없음** (`역할 없음: android`) | UNKNOWN — Kotlin·Gradle 분석 근거 0 (같은 grep 0건) · `tech_discovery.py:673` 이 build.gradle 을 매니페스트로 인식하는 것만 확인 | **환경 차단** — gradle·sdkmanager·ANDROID_HOME 없음 (JDK 1.8 만 있음) | **환경 차단** — 같은 근거 | **환경 차단** — adb·emulator 없음 | UNKNOWN (서명·스토어 = 승인 사안 · 로드맵 131행) |
| **플랫폼 · Windows** | **부분** — 6 역할에만 선언 (D8) | **지원** (선언 근거 문구 + 이번 실행이 이 PC Windows) | UNKNOWN (선언 unknown) | **지원** — 이번 pytest 67 passed (Python 한정) | UNKNOWN | **환경 차단** (승인 계약) |
| **플랫폼 · Linux** | 부분 (같은 6 역할 · 값 전부 unknown) | UNKNOWN | UNKNOWN | **환경 차단** [추정] — WSL 배포판 없음 · docker 없음 | UNKNOWN | UNKNOWN |
| **플랫폼 · macOS** | 부분 (같은 6 역할 · 값 전부 unknown) | UNKNOWN | **환경 차단** — 이 PC 는 Windows | **환경 차단** — 같은 근거 | UNKNOWN | UNKNOWN |

확인표에서 드러난 차이 (제안만 · 수정 안 함):
1. iOS·Android 는 선언이 `unknown` 인데 이 PC 실측은 «환경 차단» — 선언의 `env_blocked` 는 근거 문구가 있어야 하므로(agent-manifest.yaml:41-49) 지금 실측 출력이 그 근거가 될 수 있음.
2. `toolchain detect: dynamic` 은 이름만 있고 탐지 코드가 없음 → Q04 ② 의 «실제 가용성 동적 탐지» 는 아직 선언 단계.
3. 기술 조사 역할과 기존 `tech_discovery.py` 가 선언·지침에서 이어져 있지 않음 (로드맵 129행 «우선 재사용» 요구와 대조 필요).
4. iOS·Android 전담 역할을 새로 만들지, 기존 역할의 platform 칸으로 흡수할지는 미정 — 로드맵 127행이 «확정 총수·일괄 생성 지시 아님» 이라 이 문서는 현황만 적음.

## 7. 미확인 항목

- 46개 원본 목록 (이번에 새 검색 안 함)
- 57 의 10-27 시점 재계산 (12-13 문서 인용)
- HEAD 판 로더 실제 실행 결과 (머리말 수 14 로 추정만)
- implementer 의 `.md` 본문과 선언 레코드 본문 동일 여부 (D4)
- 각 역할의 실제 작업 수행 기록 (선택·로드까지만 확인)
- 다른 PC 의 도구 유무 (전파 대상 · 제외)
- WSL 상태 (출력 글자 깨짐 · `--install` 안내로 미설치 추정)
- 사용자 «40개» 가 사본 40 을 뜻했는지 (12-23 시점 발언이라 그렇게 추정)

## 12-25 13:4x 재측정 (HEAD f2934209 · 같은 명령)
| # | 12-24 (HEAD b3f3dd23 / 작업본) | 12-25 HEAD f2934209 [확인] |
|---|---|---|
| A·B 원본 사본·고유 | HEAD 40·19 / 작업본 48·27 | **48 · 27** (작업본도 같음) |
| 배포본 `.claude/agents/*.md` | HEAD 19 / 작업본 27 | **27** |
| C `load_agents()` | 40 (고유 40) | **40 (고유 40)** |
| J `agent-manifest.yaml` | 미커밋 | **커밋됨 (3ac3e174 · 12-24)** |
| F `roles` | 52 · 선택 32 · 선언만 19 · main 1 · 오류 0 | **같음** |
| L Q03·R793 시험 | 67 passed (4파일) | **125 passed** (`test_q03_*`·`test_r793_*` 전체) |
- 결론: 12-24 문서의 «40 이 두 뜻(HEAD 원본 사본 40 · 작업본 로드 40)» 겹침은 3ac3e174 커밋 뒤 해소 — 지금 HEAD 원본 사본 48(고유 27)·로드 40 으로 서로 다른 숫자. 46(사용자 원문 목록)은 그대로 UNKNOWN 유지(리뷰 지시).
- 6절 능력 지원 범위표 근거 재확인 (12-25 13:4x · R793#2) [확인]: 역할 선택 performance·technology-research 선택됨 · ios·android·mobile = «역할 없음» · 도구 python·node·java·git 있음 / dotnet·gradle·adb·xcodebuild·swift·kotlinc·flutter·docker 없음 · `toolchain detect: dynamic` 은 여전히 모양 검사(agent_sdk.py:228·275)만 = 표 값 변화 없음. 표의 «제안 4건»(iOS·Android 전담 역할 여부 등)은 사용자·검토자 결정 대상 그대로.
