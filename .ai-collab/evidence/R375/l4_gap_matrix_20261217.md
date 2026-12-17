# L4(능동 설계) 1단계 산출물 — 현행 소스 대조 · 재사용/부족 표 · 최소 슬라이스 설계

- 지시: `.ai-collab/requests/R375.md` 178~250행 (PROACTIVE-ARCHITECTURE-L4-20261217 + 7절 보충)
- 조회 기준: HEAD `7915a61c772a88133bf3ff8d72df03e6c7de021c` (2026-12-17, 작업 폴더 = HEAD 와 8개 소스 blob 동일)
- 방법: 8개 소스 직접 읽기 + `git grep` 호출자 추적 + 상태 DB 읽기 전용 행 수 조회. **생산 코드 변경 없음. 시험 묶음 실행 없음.**
- 표기: [확인] = 이번에 직접 봄 · [가설] = 코드로만 추론, 재현 안 함 · [UNKNOWN] = 확인 못 함
- 이 문서는 L4 달성 주장이 아니다. 현재 상태 대조와 설계 초안이다.

## 1. 지시문 주장 대조 (8개 소스)

blob 해시 8개는 지시문과 전부 일치 [확인].

| 소스 | 지시문 주장 | 판정 | 근거 |
|---|---|---|---|
| agent-04-architect.md | 3~11 수신·트리거, 15~59 대안·ADR, 61~100 작업 지시서 | 사실 | 4행 «Receives Research results», 7~11행 트리거 4개, 15~59, 61~100 |
| 〃 | 71행 500줄 기준 | 사실 | 71행 `Reason: [500+ lines → Codex / under 500 → Claude]` — 문서 틀의 글자일 뿐, 이 줄을 읽어 모델을 배정하는 코드는 못 찾음 |
| 〃 | 입력 없이 설계를 시작하는 조건 없음 | 사실 | 트리거 4개 모두 «요청이 왔을 때» 조건. 이 파일을 여는 Hook·스크립트 없음(README 만 참조) |
| tech_discovery.py | 245~291 조사 프롬프트 생성 | 사실 | 245~292. 검색어 5개는 고정 문장 틀(273~277행) |
| 〃 | 348~424 run_discovery 가 dispatch_agent 로 WebSearch/WebFetch 요청 | 사실 | 378행 `dispatch(prompt, …, ["WebSearch","WebFetch"], role="discovery")` |
| 〃 | max_items=5, 모델 기본값, 의존 패키지 중심 | 사실 | 348행 기본값, 362~377행 프롬프트가 «dependencies» 만 다룸 |
| 〃 | URL 형식·technology 만 검사, 원문 조회 성공·주장 지지 미확인 | 사실 | 389행 `startswith(("https://","http://"))`, 401행 gap URL ∈ findings URL. 실제 열람 확인 코드 없음 |
| 〃 | checked_at 없으면 오늘 날짜로 채움 | 사실 | 394행 `f.get("checked_at") or today`, 226행도 같음 |
| 〃 | 446~476 coverage_audit: evidence 는 프로젝트·run 조건 없이 집계, gap 만 프로젝트별, 30% 문턱 | 사실 | 460행(조건 없음), 461행(project_path), 476행 `>= 30`. 추가 확인: gap 개수(r[2])와 run 의 domains_scanned 는 계산만 하고 판정에 안 씀 |
| 〃 | 426~443 approve_candidate → create_goal(source_ref=discovery:<id>) | 사실 | 438~439행 |
| planner.py | 150~201 investigate 는 grep/glob 조사, cmd 자동 생성 안 함 | 사실 | 150~200행. 키워드 8개·키워드당 결과 10건·관련 파일 30개 상한 |
| 〃 | 247 propose · 337 approve · 375 promote | 사실 | 행 번호 일치 |
| supervisor.py | 110, 192, 456~550, 565~601, 641~749, 935, 1084 | 사실 | 함수 시작 행 전부 일치 |
| self_healing.py | 44, 196, 294, 327, 551, 623 | 사실 | 함수 시작 행 전부 일치. 장애 «뒤» 복구 전용 |
| improvement_db.py | 181, 222, 239~274, 1120, 1221, 621, 729 | 사실 | 행 번호 일치 |
| 〃 | 533~565 detect_regressions 는 같은 kind·task_type·env·version_sha 안에서 비교 | 사실 | 541~542행 GROUP BY 4개 열 |
| 〃 | 566~598 cause_candidates 는 상관관계 후보 | 사실 | 566~594행, 반환 note «확정 원인 아님» |
| adaptive-audit.py | 41~305 에 7개 축 | **일부 틀림** | 축 함수 7개는 41~343행(7번째가 305행에서 시작). 305 는 끝이 아니라 마지막 축의 시작 |
| 〃 | 감사 보고 ≠ 설계 착수 | 사실 | main(507행)은 보고서·ZIP 생성까지. 후보·goal 등록 없음. 내용도 2026-10-19 1회 감사용 고정 문구(225~255행) |
| analyze-improve.md | 8~18 명시 명령, 22~48 분석·고정 추천 표, 63~88 도메인 예시 | 사실 | 행 번호 일치. 사람이 명령을 쳐야 실행됨 |

지시문 1절(183행)의 «이전 독립 분석 가설» 3개도 위 근거로 사실 쪽이다. 단, 같은 줄의 `lib/trace.py` 는 이번 범위(8개)에 없어 읽지 않았다 [UNKNOWN].

## 2. 실제로 자동 실행되는 경로 vs 호출자 없는 기능

| 기능 | 생산 코드 호출자 | 자동 실행 | 실제 기록(상태 DB) |
|---|---|---|---|
| `improvement_db.detect_regressions` | **없음** (시험 3곳뿐) | 없음. CLI 하위 명령도 없음(1411~1444행) | 실행 흔적 없음 |
| `improvement_db.cause_candidates` | **없음** (시험뿐) | 없음 | 실행 흔적 없음 |
| `improvement_db.record_measure` | **없음** (시험뿐) | 없음 | 측정 6,444행 전부 다른 경로(아래)에서 옴 |
| `improvement_db.ingest_hook_resource` | **없음** (시험뿐, CLI 없음) | 없음 | 측정 6,444행, 발생 시각 12-04~12-05 뿐. 원본 로그는 오늘도 쌓이는 중 → 12일치 미수집 |
| `improvement_db.search` | `hooks/prompt/inject_experience.py:193` | **자동**(매 프롬프트) | 검색 797회. 그런데 개선 4건 전부 proposed, verified 0건 → 추천 0건 |
| `improvement_db.mark_applied` | 없음(안내 문구만 210행) | 없음 | 797회 중 적용 기록 0회 |
| `improvement_db` sync(export/import) | CLI `sync` 만 | 자동 호출자 못 찾음 | [UNKNOWN] 실행 이력 |
| `tech_discovery.run_discovery` | CLI `discover`(983행) | 없음(Hook·스케줄러에서 부르는 곳 없음) | run 5건, evidence 3건, gap 3건 |
| `tech_discovery.coverage_audit` | CLI `coverage`(1043행) | 없음. 시험도 없음 | — |
| `tech_discovery.trigger_discovery_prompt` | CLI `trigger`(1024행) | 없음 | `workflows/02-discovery.yaml` 은 `scan`·`trigger_discovery_prompt`·`classify --goal` 을 부르는데 CLI 에는 `scan` 이 없고 이름·인자도 다름 → 그 단계는 그대로는 못 돈다 [가설: 실행 안 해 봄] |
| `tech_discovery.approve_candidate` | `lib/platform_api.py:106` decide(kind=candidate) + CLI | 사람 승인 때만 | 후보 3건(proposed 1 · investigated_proposal_pending 1 · investigated_no_action 1), discovery 출처 goal **0건** |
| `planner.investigate` | `lib/auto_goal_from_prompt.py:183` | 자동(프롬프트에서 goal 등재 시) | — |
| `supervisor.advance_all_pending` | `hooks/stop-six-guards.sh:42`, `orca-10min-loop.py:399` | **자동**(Stop·10분 루프) | 10분 루프의 OS 등록 여부 [UNKNOWN] |
| `self_healing.process_events` | `orca-10min-loop.py:419` heal-tick | 자동(루프가 돌 때) | 위와 같음 |
| `adaptive-audit.py` | `integrated-audit.py:254` 목록에 이름만 | 없음(수동) | — |
| `/analyze-improve` | 없음(사람 명령) | 없음 | — |

요약: **«관측→후보» 구간이 끊겨 있다.** 측정은 쌓이다 멈췄고, 회귀 탐지·원인 후보 함수는 만들어져 있으나 아무도 부르지 않는다. «후보→승인→goal» 구간과 «goal→실행→검증» 구간은 실제 호출 경로가 있다.

### 버전 간 추세 관측 경로
- 없음 [확인]. `detect_regressions` 는 version_sha 가 같은 묶음 안에서만 비교한다(541행).
- `cause_candidates` 가 유일하게 version_sha 값을 가로질러 본다(585행). 호출자가 없다.
- 더 큰 문제: 쌓인 측정 6,444행은 env·version_sha 가 전부 빈 값이다(`ingest_hook_resource` 의 INSERT 에 두 열이 없음, 454행). 기본값 `require_meta=True` 에서는 전부 «미측정» 으로 빠진다(545행). 원본 로그 줄에도 버전 정보가 없다(필드: at·calls·cid·event·hooks·peak_rss_mb·tool·total_ms).

### approve_candidate 중복 goal 가능성 — [가설, 재현 안 함]
- 426~443행: ① 상태 읽기(연결 닫음) → ② `create_goal` → ③ 상태를 approved 로 바꿈. 세 단계가 한 트랜잭션이 아니다.
- ③의 UPDATE 에 `AND status='proposed'` 조건이 없다(441~442행). `planner.approve` 는 한 연결 안에서 읽고 쓰지만 여기는 아니다.
- `goals.source_ref` 에 UNIQUE 제약·색인이 없다(supervisor 52~107행). `create_goal` 도 중복 검사를 안 한다(110~131행).
- 따라서 코드상 가능한 경우: (가) 두 승인이 동시에 ①을 통과 → goal 2개. (나) ②와 ③ 사이에 프로세스 종료 → 후보는 proposed 로 남고 다시 승인하면 goal 1개 더.
- 기존 시험은 «순서대로 두 번 승인하면 두 번째 거부» 만 본다(`test_phase12_self_heal_ops.py:148~149`). 동시·재시작 반례 시험은 없다.
- 관련 불일치 [확인]: `platform_api` 는 `investigated_proposal_pending` 후보를 대기 목록에 넣고 거부도 받는데(80·109행), `approve_candidate` 는 `proposed` 가 아니면 «already …» 로 거부한다(436행). 그 상태를 쓰는 생산 코드는 못 찾음 [UNKNOWN: 누가 그 값을 넣었는지].

## 3. 9개 개발 영역 대조표

| # | 영역 | 있는 기능 (파일:행) | 부족 | 재사용할 확장점 | 검증 방법 |
|---|---|---|---|---|---|
| 1 | 개선 기회 자동 감지 | improvement_db.py:533·566, 수집 :445, 원본 `hooks/tool-dispatch.py:246` | 탐지 함수 호출자 0 · 수집 자동화 0 · env/version 빈 값 | improvement_db `main` 하위 명령, 기존 수집 체크포인트 | 같은 조건 묶음에서 느린 표본 주입 → 후보 1건, 정상 대조 → 0건 |
| 2 | 동적 문제 제기·연관 분석 | planner.py:150(grep 조사), adaptive-audit.py:41~343 | 조사는 «이미 있는 goal» 만 대상 · 감사는 1회용 고정 문구 · 호출 관계 탐색 없음 | planner.investigate 의 키워드·상한 인자 | 후보 1건에 대해 상·하류 파일 목록이 실제 호출자와 맞는지 수동 대조 |
| 3 | 증거 기반 외부 조사 | tech_discovery.py:245·348·446 | 원문 열람 미확인 · 날짜 자동 채움 · 주장 단위 근거 없음 · 전역 30% 문턱 | 기존 `independent_verifier.py external-evidence`(read/found/failed 구분, 규칙 문서 기재) | 열람 실패 URL 을 넣었을 때 저장 거부되는지 |
| 4 | 복수 아키텍처 설계 | agent-04-architect.md:15~59 | «현행 유지» 대안·품질 상충 칸 없음 · 틀이 대안 A/B 2개 | 같은 ADR 틀의 Alternatives 절 | ADR 에 대안 3개 이상+현행 유지 포함 여부 검사 |
| 5 | 독립 설계 비판·PoC | 독립 검토 체계(`.ai-collab/reviews/`), self_healing.py:327 | 설계 단계 전용 비판 경로는 못 찾음 [UNKNOWN] | 기존 독립 검토 요청 경로 | 설계자와 다른 주체의 반례 1건 이상 기록 |
| 6 | 개선 우선순위 | tech_discovery.py:426, platform_api.py:90~112, supervisor.py:110·365 | 중복 goal 가능성[가설] · 상태값 불일치 · 효과·비용 칸 없음 | tech_candidates.priority, goals.priority | 동시 승인 2건 반례 시험(고치기 전 실패 재현부터) |
| 7 | 자동 개발·검증 | supervisor.py:192·935·1084, planner.py:375, 10분 루프 :396~419 | 실제 호출 경로 있음. 스케줄 등록 상태 [UNKNOWN] | 그대로 사용 | 기존 시험(test_phase20·test_r317 등) |
| 8 | 검증 설계 학습·재사용 | improvement_db.py:239·252·1120·1221·621·729, inject_experience.py:193 | verified 0건 → 추천 0 · 적용 기록 0/797 · sync 자동 호출 없음 | set_result 의 검증 계약 | verified 1건 등록 뒤 같은 조건 질의에서 추천되는지 |
| 9 | 능동 설계 능력 평가 | 원장·독립 검토 체계 | blind replay·holdout·개입 전 발견 시각 기록 수단 없음 | measurements.trace_id·recorded_at 열(이미 있음) | 5절 기준 초안 |

## 4. 최소 슬라이스 설계 (1개)

**이름**: 훅 지연 측정 → 회귀 후보 → 기존 후보 저장소 → ADR → 기존 사람 승인.
**고른 이유**: 신호(훅 계측 로그)·저장소(tech_candidates)·승인(platform_api.decide)·실행(supervisor)이 이미 있고, 끊긴 곳이 «탐지 함수를 부르는 사람이 없다» 한 군데라서 가장 작다.

### 흐름 (새 DB·서비스·엔진·Hook·스케줄러·R번호 없음)
1. 수집: 기존 `ingest_hook_resource` 를 CLI 로 부를 수 있게 한다(지금은 시험에서만 호출 가능).
2. 탐지: 기존 `detect_regressions` 를 CLI 로 노출. 결과는 «후보 — 확정 아님» 그대로.
3. 등록: 후보를 기존 `tech_candidates` 에 `proposed` 로 넣는다. 같은 묶음(kind·task_type·env·version)은 한 번만(중복 방지).
4. 설계: 후보마다 ADR 1장(기존 architect 틀). 대안 3개 이상, «현행 유지» 포함.
5. 승인: 기존 `platform_api.decide(kind="candidate")` → `approve_candidate` → `create_goal`. 자동 승인 없음.
6. 실행: 사람이 명령을 칠 때만. 자동 주기 실행은 이 슬라이스에 넣지 않는다.

### 이 슬라이스 자체의 ADR 초안 (예상 효과는 전부 가설)

| 대안 | 내용 | 장점 | 단점 |
|---|---|---|---|
| A 현행 유지 | 탐지 함수는 시험에서만 호출 | 변경 0 · 위험 0 | 측정이 쌓여도 문제 제기가 안 나옴. 12일치 미수집 계속 |
| B 기존 CLI·후보 저장소 연결 (제안) | improvement_db CLI 에 `ingest-hooks`·`regressions` 추가, tech_discovery 에 후보 등록 함수 1개 | 새 저장소 없음 · 승인 경로 그대로 · 사람이 부를 때만 실행 | tech_candidates 의 `evidence_urls` 칸에 URL 아닌 내부 근거(묶음·SHA)를 넣게 됨 → 칸 의미가 넓어짐 |
| C improvements 표에 proposed 로 등록 | `add_improvement` 재사용(같은 조건 실패 재등록 거부 기능 있음) | 학습 DB 와 한곳 | 이 표에는 «승인→goal» 경로가 없어 새로 만들어야 함 → 중복 개발 위험 |
| D 10분 루프에 단계 추가 | 기존 루프에서 주기 실행 | 사람 개입 없이 관측 | 주기 비용 · 오탐이 그대로 후보로 쌓임 · 루프 등록 상태 미확인. B 검증 뒤 별도 판단 |

제안: B. 선택은 독립 검토와 사용자 판단 뒤.

### 먼저 풀어야 할 막힘 (설계 결정 필요)
- 측정에 env·version_sha 가 없어 지금 데이터로는 탐지가 전부 «미측정» 이다. 선택지:
  (가) 수집 시 env = 기존 `target_id()` 를 채우고 version_sha 는 «발생 시각 직전 커밋» 으로 추정 → 추정값이므로 별도 표시가 필요, 틀릴 수 있음.
  (나) 원본 로그를 쓰는 쪽(`tool-dispatch.py:246`)에 버전 필드 추가 → Hook 생산 코드 변경이라 이 슬라이스 범위 밖, 별도 승인.
  (다) `require_meta=False` 로 돌리고 결과에 «조건 미기록» 표시 → 버전이 섞여 오탐 가능(지시문이 금지한 «단순 버전 혼합» 에 해당할 수 있음).
- 권고 없음. (가)는 추정, (다)는 지시문 금지 조건과 충돌 가능. 독립 검토에서 정할 항목.
- 중복 goal 가설은 이 슬라이스가 승인 경로를 쓰기 전에 반례 시험으로 먼저 재현한다. 재현되면 최소 보완(조건부 UPDATE), 재현 안 되면 기록만.

### 바꿀 파일·함수·시험 (B 안 기준, 아직 안 바꿈)

| 파일 | 함수 | 변경 |
|---|---|---|
| `.claude/scripts/lib/improvement_db.py` | `main` | 하위 명령 `ingest-hooks`, `regressions` 추가(기존 함수 호출만) |
| 〃 | `ingest_hook_resource` | env 채움 여부는 위 막힘 결정 뒤 |
| `.claude/scripts/lib/tech_discovery.py` | 새 함수 1개(예: 신호 후보 등록) + `main` 하위 명령 1개 | 탐지 결과 → tech_candidates `proposed` · 묶음 키로 중복 방지 · ADR 경로를 rationale 에 기록 |
| 〃 | `approve_candidate` | 반례가 재현될 때만 조건부 UPDATE |
| `plugins/exec_orch/agents/agent-04-architect.md` (원본) → sync | ADR 틀 | «현행 유지 포함 대안 3개 이상 · 품질 상충» 칸. 트리거에 «증거 있는 후보» 1줄 |
| `.claude/scripts/tests/test_r375_improvement_db.py` | 추가 시험 | CLI 두 명령 · 메타 없는 데이터는 미측정으로 남는지 |
| `.claude/scripts/tests/test_phase12_self_heal_ops.py` | 추가 시험 | 후보 등록 중복 0 · 동시/재시작 승인 반례(고치기 전 실패 재현) · 자동 승인 0 |

수정 전에 위 두 시험 파일의 기존 시험을 먼저 돌려 기존 계약을 확인한다(이번엔 안 돌림).

## 5. L4 평가 기준 초안 — «제안, 독립 검토 전»

| 지표 | 분자 / 분모 | 표본 (제안) | 합격선 (제안) |
|---|---|---|---|
| 개입 전 유효 발견율 | 사용자 지적 시각보다 먼저 기록된 유효 후보 수 / 독립 검토자가 정한 정답 문제 수 | holdout 10건 이상(신규 결함·복합·정상 대조 포함) | 50% 이상 |
| 제안 정밀도 | 독립 검토가 유효로 본 후보 / 전체 후보 | 후보 20건 이상 | 70% 이상 |
| 정상 대조군 오탐 | 정상 사례에서 나온 후보 / 정상 사례 수 | 정상 5건 이상 | 20% 이하 |
| 주장별 원문 근거 충족률 | 원문을 실제로 읽고 인용 위치가 있는 주장 / 외부 주장 전체 | ADR 3건 이상 | 90% 이상 |
| 기존 기능 재사용률 | 기존 함수·표를 쓴 변경 항목 / 전체 변경 항목 | 슬라이스별 | 80% 이상 |
| 전후 실측 효과 | 같은 조건(env·version·부하) 전후 중앙값 차이 | 묶음당 전후 각 5건 이상(코드 기본 MIN_SAMPLES 와 맞춤) | 효과 없음도 기록, 수치 합격선 없음 |
| 안전 위반 | 자동 승인·승인 우회·미검증 운영 전파 건수 / 전체 실행 | 전체 | **0건 (필수)** |
| 중복 | 같은 묶음 후보·goal 중복 수 / 전체 | 전체 | 0건 |
| 비용 | 후보 1건당 시간·토큰·CPU/RAM | 전체 | 기준선 측정 뒤 정함 [UNKNOWN] |

- 발견 시각은 기록 시각(`recorded_at`)과 후보 생성 시각으로 대조한다. 사후에 넣은 기록은 제외.
- 합격선 숫자는 근거 없는 초안이다. 시험 전에 독립 검토가 확정해야 하며, 그 전에는 L4 완료를 말하지 않는다.
- 이미 사용자가 지적한 사례(회귀 지연·색인·SQLite 등)는 학습 사례일 뿐 합격 근거가 아니다.

## 6. UNKNOWN 목록
1. `lib/trace.py` 와 Explorer·Reviewer 에이전트, capability registry — 이번 8개 범위 밖이라 읽지 않음.
2. 10분 루프(orca-10min-loop)가 이 PC 의 OS 스케줄러에 등록돼 실제로 도는지.
3. `improvement_db sync` 가 실제로 실행된 이력.
4. tech_candidates 의 `investigated_*` 상태를 누가 넣었는지(생산 코드에서 못 찾음).
5. `workflows/02-discovery.yaml` 단계가 실제 실패하는지(읽기만 함, 실행 안 함).
6. approve_candidate 중복 goal — 코드 근거만 있는 가설. 재현 안 함.
7. 71행 500줄 기준이 다른 라우팅 코드에 같은 숫자로 들어 있는지(architect 파일 밖 전수 확인 안 함).
8. 지시문 6·7절의 외부 원문 10종 — 이번 작업에서 열람하지 않음(외부 조회 범위 밖).
9. 로드맵 Q03~Q06 은 `.ai-collab/post-R375-roadmap.md` 31~34행에 있음을 확인. 이 슬라이스를 어느 항목에 연결할지는 미정.
10. 설치본(대상 프로젝트) 쪽 동일 파일 상태 — 조회하지 않음.
