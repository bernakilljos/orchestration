# 동적 토큰 최적화 아키텍처 — 설계 초안 · 구현 아님

> **상태**: 설계 초안(읽기 전용 조사 결과). 코드·설정·SDK 는 하나도 바꾸지 않았다. 구현 착수 조건 = R375 종결 + 사용자 승인.
> **연결 항목**: 기존 로드맵 Q02 «토큰·동적 처리» = `.ai-collab/requests/R792.md` (새 R 번호 만들지 않음). 회귀 계층화·영향 선택은 Q01, 디자인 Agent 는 Q03~Q06 기존 범위.
> **기준 커밋**: kit `b5cf594c9ca62f6c6914ac26bb7ea67bc49f8dbb` (main) · Resume `231d99e4c1ddb3fbb04688cc3bd289fbdc97dfa0` (2026-12-13) · Project1.5 `8b67639376e45d1872100b8404d991b6f69ff92a` (design-unify · 2026-10-29) · LottoClaude `610a5cf0` (2026-12-15).
> **측정일**: 2026-12-17 · 측정 스크립트 `.ai-collab/evidence/R375/token_usage_breakdown_20261217.py` (읽기 전용 · 실행 15초).
> **표기**: [확인] = 이번에 직접 관측 · [추정] = 근거 있는 가설 · UNKNOWN = 측정 불가/미조사.

---

## 1. 토큰 소비 실측 (최근 14일)

### 1.1 측정 범위와 방법

- 대상: 이 PC 의 계정 설정 폴더 4곳(`~/.claude*`) 아래 이 저장소 세션 기록 71개 파일(본 세션 20 · 서브에이전트 51). 메시지 시각이 최근 14일(2026-12-03~12-17)인 것만.
- 같은 message id 는 1번만 셈(블록별 중복 줄 16,218개 · 세션 포크 복사분 제외). 고유 모델 호출 14,125회.
- 다른 프로젝트(Resume·Project1.5·LottoClaude)의 세션 기록은 이 PC 에 없다 → 그 프로젝트의 토큰 소비는 UNKNOWN.
- 비용은 «API 단가 환산»(kit `lib/pricing.py` 단가)일 뿐 실제 청구가 아니다. 구독제 사용률(세션·주간 %)은 세션 기록에 없어 UNKNOWN.

### 1.2 전체 [확인]

| 항목 | 토큰 | 비율 |
|---|---:|---:|
| 캐시 읽기 | 5,118,275,566 | 98.75% |
| 캐시 생성 | 54,547,378 (그중 1시간 TTL 46,416,249) | 1.05% |
| 출력 | 10,147,008 (그중 thinking 2,154,643 = 21%) | 0.20% |
| 비캐시 입력 | 31,807 | 0.00% |
| 합계 | 5,183,001,759 | 100% |

- 호출당 평균 문맥 366,219 토큰 (본 세션 384,102 · 서브에이전트 148,256) · 최대 852,313.
- **소비의 본질 = «호출 횟수 × 그때의 문맥 크기»**. 새로 쓰는 글(출력)은 0.2%다.

### 1.3 모델별 · 본/서브 [확인]

| 모델 | 호출 | 캐시 읽기 | 캐시 생성 | 출력 | API 단가 환산(USD) |
|---|---:|---:|---:|---:|---:|
| claude-opus-5-5 | 13,487 | 5,037,310,236 | 48,740,592 | 9,527,963 | 1,441.84 |
| claude-haiku-4-5 | 460 | 57,347,752 | 3,841,343 | 334,505 | 12.21 |
| claude-fable-5-2 | 128 | 19,890,757 | 938,388 | 180,055 | 40.63 |
| claude-sonnet-5-5 | 20 | 2,307,198 | 277,402 | 40,883 | 1.56 |
| claude-haiku-5-5 | 30 | 1,419,623 | 749,653 | 63,602 | UNKNOWN (단가표에 없음) |

- Opus 환산액 구성: 캐시 읽기 약 1,007.5(70%) · 캐시 생성 243.7(17%) · 출력 190.6(13%).
- 단가표 결함 [확인]: `lib/pricing.py:21` 은 캐시 생성을 5분 단가(5.0) 한 종류로만 둔다. 실제 기록은 1시간 TTL 이 85%이고 공식 문서는 1시간 쓰기를 입력가의 2배로 적는다 → 환산액이 약 139 USD 과소. `claude-haiku-5-5` 항목도 없음.
- 본 세션 13,054회(96.9% 토큰) · 서브에이전트 1,071회(3.1%). 추론 수준은 전부 medium(또는 미기록).

### 1.4 세션 길이별 (세션 안 호출 순번) [확인]

| 순번 구간(본 세션) | 호출 | 캐시 읽기 | 호출당 평균 문맥 |
|---|---:|---:|---:|
| 1~50 | 490 | 96,727,561 | 204,642 |
| 51~200 | 1,078 | 399,988,695 | 373,651 |
| 201~500 | 1,583 | 647,361,305 | 412,045 |
| 501~1000 | 1,557 | 558,796,773 | 362,063 |
| 1001~2000 | 2,194 | 575,847,195 | 265,414 |
| 2001 이상 | 6,152 | 2,688,907,597 | 440,942 |

- 순번 2001 이상이 호출의 47%·캐시 읽기의 54%. 압축(compact) 경계 60회. 가장 큰 세션 하나가 1,758,347,245(34%).
- 시작 50회 안에 이미 20만 토큰 → 시작 문맥(시스템·도구·규칙·훅 주입)이 크다.

### 1.5 턴을 시작시킨 원인별 (본 세션) [확인]

| 시작 원인 | 턴 시작 수 | 호출 | 캐시 읽기 | 본 세션 대비 |
|---|---:|---:|---:|---:|
| 백그라운드 작업 완료 알림 | 698 | 7,236 | 2,829,292,135 | 57.0% |
| 사용자 직접 입력 | 900 | 3,276 | 1,119,802,092 | 22.5% |
| Stop 훅 되먹임 | 564 | 1,668 | 608,476,940 | 12.2% |
| 기타 자동 주입(사용 한도 알림·명령 출력 등) | 267 | 874 | 410,057,959 | 8.3% |

- 알림 1건당 평균 10.4회 호출, Stop 되먹임 1건당 3.0회. 사람이 시작한 턴은 4분의 1 미만이다.
- 한계: 턴 시작 뒤 다음 시작 전까지의 호출을 그 원인에 귀속시킨 값이다(알림 뒤 이어진 실제 개발 호출도 포함).

### 1.6 도구 결과 · 훅 문맥 · 반복 읽기 · 이미지 [확인]

| 도구 | 결과 수 | 문자 수 | 최대 | 2만 자 초과 | 오류 | 대기 시간(초) |
|---|---:|---:|---:|---:|---:|---:|
| Bash | 11,881 | 12,683,335 | 26,522 | 11 | 372 | 163,814 |
| Read | 702 | 3,346,864 | 51,794 | 29 | 8 | 952 |
| WebFetch | 50 | 1,034,940 | 47,603 | 24 | 3 | 247 |
| Grep | 131 | 255,443 | 16,986 | 0 | 0 | 211 |
| PowerShell | 177 | 155,667 | 14,458 | 0 | 21 | 3,249 |
| Yield | 69 | 9,836 | 618 | 0 | 11 | 53,520 |

- 훅이 남긴 글: UserPromptSubmit 주입 1,342회 1,806,355자(회당 1,346자) · 압축 직후 SessionStart 1,553,456자(압축 1회당 약 25,900자) · 세션 시작 356,041자 · Edit/Write 전후 훅 646,846자.
- 같은 파일 반복 Read: 702회 중 334회(47.6%)가 같은 세션에서 두 번째 이후 읽기. 3회 이상 읽은 파일 56개(최다 29회).
- 이미지 입력: Read 결과 속 74장(14일). 사용자 메시지 속 0장. → 이 저장소 세션에서 이미지는 상위 원인이 아니다. 문서 Agent 저장소 쪽은 UNKNOWN.
- 실패·재시도: 도구 오류 468건(Bash 372·Edit 43·PowerShell 21·기타). 오류로 인한 재작업 토큰은 UNKNOWN(귀속 기준 없음).
- 시간: 턴 소요 합 309,507초(86시간 · 958턴). Bash 대기 45.5시간 + Yield 대기 14.9시간 = 모델이 쓰지 않은 대기. 대기 자체는 토큰을 쓰지 않지만, 대기 끝 알림이 새 턴(1.5)을 만든다.

### 1.7 상위 원인 5개

1. **큰 문맥의 반복 재전송(캐시 읽기)** — 5,118,275,566 토큰(98.75%) · 호출당 366,219.
2. **백그라운드 알림이 시작한 턴** — 698건 → 7,236회 호출 · 2,829,292,135(본 세션의 57%).
3. **긴 세션** — 순번 2001 이상 6,152회 · 2,688,907,597(54%) · 평균 문맥 440,942(첫 50회의 2.2배).
4. **Stop 훅 되먹임 턴** — 564건 → 1,668회 · 608,476,940(12.2%).
5. **문맥에 쌓이는 글** — Bash 결과 12,683,335자 · 훅 주입 약 3,700,000자 · 반복 Read 334회.

### 1.8 측정하지 못한 것 (UNKNOWN)

- 구독제 플랜 사용률과 그 환산 관계(세션 기록에 없음 · `lib/usage_offload.py:45` 는 상태줄이 받은 값을 읽을 뿐 이력 저장 없음).
- 훅 글·도구 결과의 정확한 토큰 수(문자 수만 측정) · 이미지 1장당 토큰(usage 에 분리 항목 없음).
- 훅 stdout 중 실제로 모델 문맥에 들어간 비율(기록 종류 `hook_success` 는 들어간 것과 아닌 것을 구분하지 않음).
- 작업·종결 건별 토큰(원장 R 번호와 턴을 잇는 열이 없음).
- 실패·재시도 비용 · CPU·RAM·디스크 사용량(세션 기록에 없음).
- Resume·Project1.5·LottoClaude 세션의 토큰 소비(이 PC 에 기록 없음). LottoClaude 는 소스 정적 대조를 마쳤으나(§ 4) 개발 세션 토큰과 실행 시점 모델 사용량(기록 파일이 저장소에 없음)은 여전히 UNKNOWN.

---

## 2. 15개 기술 — 기존 구현 대조

| # | 기술 | 판정 | 이미 있는 것 (파일:함수:줄) | 실제 미충족분 |
|---|---|---|---|---|
| 1 | 동적 작업 분류 | 부분 | `.claude/scripts/classify-task.py:14` RULES(정규식) · `lib/router.py:119` route() · `execution-contract.md § 7` 5축 | 분류 결과가 문맥 크기·대기 방식 선택에는 쓰이지 않음 |
| 2 | 문맥 구성 | 부분 | `context-usage-pct.py:18` · `hooks/auto-compact-check.sh:74`(85%) · 설정 `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=80` · `hooks/inject-user-style.sh`(12시간 제한) | 판정이 «% 한 가지»뿐. 호출당 38만 토큰이 정상 구간으로 취급됨. 훅 주입이 내용이 같아도 매번 붙음(회당 1,346자) |
| 3 | 프롬프트 캐시 | 있음(자동) | Claude Code 자동 캐시(실측 98.75% 읽기) · API 경로 `lib/prompt_cache.py:16`·`:80` · `docs/caching-strategy.md` | 캐시 재생성 54,547,378 토큰의 원인 분해 없음(유휴 만료·압축·설정 변경 구분 불가) · 단가표 1시간 쓰기 누락 |
| 4 | 의미 diff | 부분 | `lib/independent_verifier.py:502` impact_selection(변경 파일→시험) · `design-gate.py:87` compare · `:199` image_diff_ratio | 문서 패키지(OOXML 파트) 단위 구조 diff 없음 |
| 5 | 내용 주소 캐시 | 부분 | `lib/independent_verifier.py:3436` code_fingerprint · `gate-isolated.py:125~140` 회귀 결과 재사용 · Project1.5 `app/parsers/image_encoder.py:29~70` · Resume `scripts/capture_pages.py:65` reuse | kit 공통 문서 검증에는 없음(매번 전체 렌더·전체 읽기) |
| 6 | 증분 계산 | 부분 | `session-history-db.py:216` ingest_file + `:123` ingest_state · `lookup-rule.py:150` build_index(변경 시 재구성) | 문서 렌더·검토의 쪽 단위 증분 없음(kit) |
| 7 | 의존 무효화 | 부분 | impact_selection(import·호출자) · `approval-gate.py:395` 승인 시점 스크립트 해시 · Resume `capture_pages.py:33` MASK_POLICY·DPI·렌더러를 재사용 조건에 포함 | 마스터·테마·스타일·수식 의존에 따른 범위 확대 규칙 없음 |
| 8 | 점진 공개 | 있음 | 스킬·지연 도구(호출 때만 로드) · `lookup-rule.py:221` rank · 규칙 파일 경로별 로드 | 프로젝트 지침 묶음이 매 세션 전부 로드(시작 20만 토큰의 일부 · 구성비 UNKNOWN) |
| 9 | 모델 라우팅 | 있음 | `lib/router.py:119` · `lib/usage_offload.py:66` level_of · `:85` offload_target · `:76` stop_reached | 실측상 Opus 97% · 서브에이전트 3%. 규칙은 있으나 «장황한 작업의 서브 위임»이 실제로 드묾 |
| 10 | 로컬 결정적 처리 | 있음 | `verify-office-package.py:136` · `verify-ppt-overflow.py:54` · `verify-render-coverage.py:148` · `verify-docx-pages.py:36` · `verify-image-fit.py` · `hooks/tool-dispatch.py` | 로컬 검사 출력이 길게 문맥으로 들어옴(Bash 12,683,335자) — 요약 출력 계약 없음 |
| 11 | 적응 동시성 | 있음 | `lib/repair_sandbox.py:416` agent_counts_by_memory · `:836` memory_admission · `:399` worker_cap | 토큰 축은 admission 에 없음(RAM·CPU 만) |
| 12 | 체크포인트·재개 | 있음 | `auto-save-next-actions.py` · `resume-last-24h.py` · `.claude/state/next-actions.md` · Resume `build_all.py:243` submit_api | 압축 뒤 복구 주입이 1회당 약 25,900자 — 크기 상한 없음 |
| 13 | 실험 중복 제거 | 부분 | `anti-ping-pong.py:78` · `lib/failure_circuit.py:108` fingerprint · 회귀 결과 재사용(5번) | 데이터 분석 실험 식별자(데이터·파라미터·시드)는 kit 에 없음 · LottoClaude 는 설정·seed 만 기록하고 동일 실험을 알아보지 못함(§ 4) |
| 14 | 레퍼런스 검색 | 있음 | `lib/independent_verifier.py:243` record_external_evidence · `:284` external_evidence_rows · `inject-experience.py:50` · `lookup-rule.py` | WebFetch 결과가 통째로 문맥에(50건 1,034,940자 · 24건이 2만 자 초과) — 요약 후 반입 규칙 없음 |
| 15 | 토큰 관측 | 부분 | `session-history-db.py:79` turns 표(입력·캐시·출력·thinking·문맥) · `statusline_context.py:853` cache_hit_rate · `:1160` · `cost-dashboard.py` · `audit-tokens.py:132~228`(정적 규칙) | 턴 시작 원인·도구별 문자 수·원장 R 번호 연결·서브에이전트 귀속 없음 → 1.5~1.6 표를 지금은 임시 스크립트로만 낼 수 있음 |

요약: 15개 중 **있음 7 · 부분 8 · 없음 0**. 새 엔진이 필요한 항목은 없고, 미충족분은 전부 기존 함수의 입력·출력을 넓히는 일이다.

---

## 3. 문서·디자인 Agent — 실제 호출 관계와 특화 설계

### 3.1 지금의 호출 관계 [확인]

**Resume (231d99e4)**

```mermaid
flowchart LR
  A["build_all.py:310 default_pipeline<br/>config pipeline 명령 순차 실행"] --> B["build_*.py · slide_fit.py:75 fit_slides<br/>DOCX·PDF 생성"]
  B --> C["word_render.py:82 judge<br/>word_render_core.py:18 render<br/>Word 격리 렌더 → render_ledger.json"]
  C --> D["capture_pages.py:65 reuse 또는 :34 render<br/>쪽 PNG + manifest.json(image_sha256)"]
  D --> E["page_review.py:62 vis_of · :33 pix_hash<br/>page_ledger.py:73 build"]
  E --> F["육안 기록 data/visual_reviews.json<br/>png_sha256 일치 때만 인정 (page_ledger.py:119~120)"]
  F --> G["metrics_ledger.py:187 build · rubric_eval.py:90 evaluate"]
  G -->|미달| B
```

- 이미 있는 재사용: 문서 전체 SHA·렌더 PDF SHA·DPI·렌더러·마스킹 정책·쪽수·이미지 SHA 가 모두 같을 때만 캡처 재사용(`capture_pages.py:65`). 육안 판정은 쪽 PNG SHA 가 같을 때만 유효(`page_ledger.py:119~120`). 재빌드로 PDF SHA 만 바뀐 쪽은 픽셀 해시로 «렌더 동일» 승계(`page_review.py:33`, `:62`) — 이전 커밋의 직접 육안 기록을 앵커로 재계산.
- 입력 지문·환경 기록: `build_all.py:25` fingerprint(데이터·설정·스크립트·원본) · `:33` provenance(파이썬·라이브러리 버전).
- 비어 있는 곳: 캡처 재사용 단위가 «문서»다. 문서가 한 글자라도 바뀌면 전 쪽을 다시 렌더한다(렌더는 로컬이라 토큰 0). AI 가 어느 쪽을 다시 봐야 하는지 알려 주는 «재검토 대상 목록» 출력이 없다 → 사람이/모델이 원장을 읽고 판단한다.

**Project1.5 (8b676393)** — 문서를 만드는 쪽이 아니라 읽는 쪽(증빙 판독)이다.

- `app/parsers/image_encoder.py:53` encode_raw_to_image_data_uris 가 (원본 SHA-256, 쪽 수, 배율, 최소 폭, 품질)을 키로 결과를 메모리 캐시(`:29~70`). `app/parsers/doc_formats.py:2960~3002` 추출 캐시와 통계 함수. `app/parsers/sheet_images.py:245` extract_images 는 시트·셀 위치와 함께 이미지 추출.
- 화면 검증: `scripts/verify_render_sweep.py:106` · `scripts/verify_stale_render.py:403` judge(소스가 프로세스보다 새로우면 실측 무효).

**kit 공통 (b5cf594c)**

- `verify-docx-visual.py:20` docx_to_pdf → `:32` pdf_to_pngs(전 쪽) · `render-ppt-multi.py:70` build_pptx · `verify-ppt-overflow.py:54` scan_dir · `verify-render-coverage.py:148` verify · `verify-office-package.py:27` _ooxml_common(파트·관계 검사) · `design-gate.py:184` cmd_image_baseline · `:199` image_diff_ratio.
- `plugins/design_ppt/commands/design_ppt.md:162` 는 슬라이드 PNG 를 매 반복마다 전부 Read 하도록 적혀 있다. 지문·재사용 조건이 없다.

### 3.2 미충족분만 설계 (새 엔진·DB·스케줄러 없음)

**(가) 단위 지문** — 기존 `verify-office-package.py` 가 이미 패키지를 열어 파트·관계를 읽는다. 여기에 «파트별 SHA + 관계 그래프» 출력만 더한다.

| 형식 | 검증 단위 | 지문에 넣는 것 | 간접 의존(바뀌면 범위 확대) |
|---|---|---|---|
| PPTX | 슬라이드 | 슬라이드 XML + 그 슬라이드가 참조하는 미디어 | 레이아웃 → 마스터 → 테마 · 글꼴 · 프레젠테이션 크기 |
| DOCX | 쪽(렌더 후) | 쪽 PNG 픽셀 해시(렌더 결과) | styles·numbering·theme·머리글/바닥글·구역 설정 · 앞쪽 내용 길이(쪽 흐름) |
| XLSX | 시트 | 시트 XML + 공유 문자열 중 참조분 | 수식 참조 시트 · 이름 정의 · styles · 차트·피벗 원본 범위 |
| PDF·이미지 | 쪽 | 쪽 픽셀 해시 | 없음 |
| 모든 형식 공통 | — | 렌더러 이름·버전 · DPI · 마스킹 정책 · 글꼴 목록 · 검토 기준 버전 · 검토 모델 | 하나라도 다르면 재사용 금지 |

**(나) 검증 범위 자동 확대 규칙**

- 공통 파트(마스터·테마·styles·numbering·공유 설정)가 바뀜 → 전체 재검토.
- DOCX 는 구조 diff 로 범위를 줄이지 않는다. 쪽 흐름 때문에 **렌더 후 쪽 픽셀 해시**만 근거로 삼는다(Resume `page_review.py:33` 와 같은 방식). 바뀐 쪽 + 앞뒤 1쪽을 재검토 대상에 넣는다.
- XLSX 는 바뀐 시트 + 그 시트를 수식으로 참조하는 시트(1단계씩 끝까지) + 그 범위를 원본으로 쓰는 차트.
- 의존 관계를 읽지 못했거나(알 수 없는 파트·깨진 관계) 지문 기록이 손상됐으면 전체 재검토(보수적 기본값 · 로드맵 «불명 영향은 전체 실행»과 같은 원칙).

**(다) 증분 렌더링** — 렌더·캡처는 로컬이라 토큰을 쓰지 않는다. 그래서 «렌더는 항상 전부, AI 판독만 증분»을 기본으로 둔다. 렌더 자체의 증분(슬라이드별 내보내기)은 시간 절감이 실측될 때만 2차 후보.

**(라) 같은 캡처의 AI 재분석 제거** — Resume `data/visual_reviews.json` 형식(문서·형식·쪽·png_sha256·검토자·판정·근거)을 kit 공통 계약으로 올린다. 새 저장소가 아니라 산출물 옆 JSON 파일 그대로.

- 캡처 단계가 `재검토 대상 = {PNG SHA 가 유효한 검토 기록에 없는 쪽} ∪ {의존 확대로 들어온 쪽}` 을 한 줄 목록으로 출력한다. 모델은 그 목록의 PNG 만 Read 한다.
- 바뀐 쪽은 전체 쪽 PNG 를 그대로 본다(잘라낸 변경 영역만 보여 주지 않는다 — 주변 맥락 없는 판정은 품질 위험). 변경 영역 좌표는 `design-gate.py:199` 방식의 픽셀 차이로 계산해 «어디가 바뀌었는지» 글로만 덧붙인다.

**(마) 줄이지 않는 것**

- 최초 전체 검토: 검토 기록이 하나도 없는 문서는 전 쪽 대상.
- 최종 전체 검토: 제출·종결 직전 1회는 지문과 무관하게 전 쪽을 본다(강제 전체 실행).
- 독립 검증: 독립 검토자의 기록은 구현자 기록과 따로 센다(`page_ledger.py:119` 의 reviewer 구분 그대로). 구현자 기록으로 독립 검토를 대체하지 않는다.
- 이미지 해시·자동 배치 검사는 «다시 볼 필요가 없음»만 판정한다. 품질 승인은 여전히 육안 기록이 한다.

**(바) 디자인 토큰·피드백 재사용** — 이미 있는 것을 연결만 한다: `lib/brand_tokens.py`, `design-gate.py` 기준 이미지, `anti-ping-pong.py:78`(같은 수정 되돌림 감지), `inject-experience.py:50`(이전 실패·해결 주입). 사용자 디자인 피드백의 구조화 기록은 기존 경험 저장(`save_solution.py`)에 «문서 종류·요소·규칙» 꼬리표를 붙이는 것으로 충분하다 [추정 · 저장 형식 실측 필요].

### 3.3 개선 전후 순서

```mermaid
sequenceDiagram
  participant M as 모델
  participant L as 로컬 도구(기존 스크립트)
  participant J as 검토 기록(JSON)
  Note over M,J: 지금 — 반복마다 전 쪽을 다시 봄
  M->>L: 생성·렌더·캡처
  L-->>M: PNG n장 경로
  M->>M: PNG n장 전부 Read
  Note over M,J: 개선 후
  M->>L: 생성·렌더·캡처(항상 전부)
  L->>J: 쪽 PNG SHA 와 유효 기록 대조 + 의존 확대
  L-->>M: 재검토 대상 k쪽 목록 + 바뀐 위치 설명
  M->>M: k쪽만 Read
  M->>J: 판정·근거 기록(png_sha256 포함)
  Note over M,J: 종결 직전 1회 — 전 쪽 강제 검토 + 독립 검토
```

---

## 4. LottoClaude — 소스 정적 대조 결과 (공개 요약)
> **기준**: 커밋 `610a5cf0` (2026-12-15) 읽기 전용 사본. 실행·import 없이 읽기와 정적 검색만 했다 → 실행 시간·호출 횟수는 UNKNOWN.
> **공개 범위**: LottoClaude 는 비공개, 이 문서가 있는 저장소는 공개다. 파일 위치·경로·약점 상세는 싣지 않고 로컬 상세본에만 둔다. 아래는 구조 수준 결론이다.

### 4.1 결론
- **분석 경로(수집·학습·생성·백테스트·ML·보고서)는 모델을 부르지 않는 로컬 계산이다 [확인 · 정적].** 따라서 여기를 고쳐도 모델 토큰 직접 절감은 0 에 가깝고, 효과는 계산 시간 쪽이다 [추정].
- 실행 시점 모델 토큰은 분석과 무관한 서비스 기능에서만 쓴다. 일부 호출은 사용량 기록이 없어 먼저 관측을 보강해야 한다.
- 개발 세션 토큰은 이 PC 에 기록이 없어 UNKNOWN.

### 4.2 후보 11개 대조 (전부 «부분» — 이미 있는 장치 위에 보완)
| 후보 | 이미 있는 것 | 부족한 것 |
|---|---|---|
| 신규 데이터 증분 처리 | 수집·저장은 증분 | 학습·통계는 데이터가 그대로여도 반복 |
| 특징·통계 캐시 | 화면 조회 캐시 | 계산 경로에는 없음 |
| 데이터 지문·실험 식별자 | 설정·seed 범위 기록 | 식별자가 무작위·시각이라 같은 실험을 못 알아봄. 데이터·라이브러리 버전 기록 없음 |
| 벡터화·배치 | 일부 numpy | 생성·학습은 순수 파이썬 반복(비중 미측정) |
| 체크포인트 | 엔진 상태 저장·복구 | 긴 실험은 끝에서만 저장 |
| 동일 실험 중복 방지 | 원장 id 중복 차단 | 같은 설정·데이터의 재실행은 통과 |
| 적응형 실험 예산 | 시도 횟수 조절 일부 | 개선 없는 실험 조기 중단 없음 |
| 자원 기반 병렬 | 프로세스 수 상한 | RAM 기준·BLAS 스레드 제한 없음 |
| 시간 순서 검증 | 여러 경로에서 지킴 | 일부 백테스트는 안 지킴 |
| 무작위 기준 비교 | 여러 경로에 있음 | 일부 평가에는 기준 팔 없음 |
| 데이터 누출·과적합 | 스케일러를 훈련 구간에만 맞춤 | 누출 구조 3건 · 다중 비교 보정 UNKNOWN |

### 4.3 최소 후보 (새 엔진 없음 · 효과는 전부 [추정])
| # | 후보 | 예상 효과 | 확인 시험 |
|---|---|---|---|
| L1 | 조합 채점 때 반복하는 이력 서명을 한 번만 집계 | 계산 시간 | 같은 seed 로 전후 결과 완전 일치 · 이력을 바꾸면 결과도 바뀌는지 역검증 |
| L2 | 격자 실험에서 정답과 무관한 생성 결과 재사용 | 생성 호출이 회차 수만큼 감소 | 켬·끔 결과 완전 일치 · 상태가 바뀌면 재계산 |
| L3 | ML 결과 캐시 조건에 데이터 버전 추가 | 불필요한 재학습과 낡은 결과 제거 | 회차 추가 → 재계산 · 같은 조건 → 적중 |
| L4 | 실험 지문 기록(자동 생략은 기본 꺼짐) | 중복 실험 알림(빈도 미측정) | 데이터·seed·버전이 바뀌면 지문도 바뀜 |
| L5 | 기록 없는 모델 호출에 기존 사용량 기록 연결 | 직접 절감 0 · 실측의 전제 | 모의 응답으로 기록 1줄 |

당첨 확률이나 정확도 개선은 주장하지 않는다. 검증 누출은 절감이 아니라 검증 타당성 문제라 따로 다룬다.

### 4.4 남은 UNKNOWN
실행 시간·중복 실행 빈도 · 실행 시점/개발 세션 토큰 · 운영 PC 의 실제 라이브러리 버전 · 강제 중단 뒤 재개. 실험 스크립트 약 1,500개는 정적 검색과 표본 읽기로만 확인했다.

## 5. 공식 자료 대조 (확인일 2026-12-17)

| 출처 | 읽기 | 핵심 인용 | 설치 버전 | 우리 쪽 | 채택/기각 |
|---|---|---|---|---|---|
| https://code.claude.com/docs/en/costs | 전체 읽음 | "Claude Code automatically optimizes costs through prompt caching" · "Thinking tokens are billed as output tokens" · "Agent teams use approximately 7x more tokens than standard sessions when teammates run in plan mode" · "The Session block in `/usage` shows API token usage and is intended for API users." | Claude Code 2.1.347(세션 기록) | 1.2 실측과 일치(캐시 자동). 문서 권고: 무관한 작업 사이 /clear · 장황한 작업은 서브에이전트 · PreToolUse 훅으로 출력 줄이기 · 미사용 MCP 끄기 · CLAUDE.md 200줄 이하 | 채택: 출력 줄이기 훅·서브 위임·작업 경계 정리. 기각: thinking 축소(지시서가 고난도 판단 축소 금지) |
| https://platform.claude.com/docs/en/build-with-claude/prompt-caching | 앞 39,919자 원문 · 나머지 미확인 | "Cache write tokens with a 1-hour TTL are 2 times the base input tokens price." · "The cache is refreshed for no additional cost each time the cached content is used." · "You can define up to 4 cache breakpoints" · "The lookback window is 20 blocks." | 해당 없음(Claude Code 가 관리) | 무효화 표: 도구 정의 변경 = 전체 무효 · 이미지 추가/삭제 = 메시지 구간 무효 · 추론 수준 변경 = 메시지 구간 무효 | 채택: 단가표에 1시간 쓰기 추가 · 세션 중 도구 구성·추론 수준 변경 최소화. 기각: 자체 캐시 지점 관리(Claude Code 경로에서는 조절 수단 없음) |
| https://platform.claude.com/docs/en/build-with-claude/vision | 앞 39,927자 원문 · 나머지 미확인 | "The maximum dimensions for each image are 8000x8000 px." · "Claude works best when images come before text." | 해당 없음 | 이미지 토큰 계산식·크기별 토큰 표는 원문에서 확인 못 함 | 보류: 캡처 해상도 하향은 계산식 원문 확인 뒤 판단. 계산식은 UNKNOWN |
| https://learn.microsoft.com/en-us/office/open-xml/open-xml-sdk | 전체 읽음(1,831자) | "The SDK is built on the System.IO.Packaging API" · "provides strongly-typed classes to manipulate documents that adhere to the Office Open XML File Formats specification" | .NET SDK 미사용 · python-docx 1.2.0 · python-pptx 1.0.2 · openpyxl 3.1.5 | 패키지=파트+관계 구조라는 점만 채택. 렌더 기능 언급 없음 | 기각: .NET SDK 도입(기존 `verify-office-package.py` 가 zip·관계를 이미 읽음). 채택: 파트·관계 단위 지문 |
| https://joblib.readthedocs.io/en/stable/user_guide/memory.html | 전체 읽음 | "The identifier of the cache entry is based on the pickle's representation of the input arguments." · "Across sessions, function cache is identified by the function's name." · "If it returns True, then the cached result is returned, else the cache for these arguments is cleared and recomputed." | joblib 1.5.3 | 함수 코드 변경 시 무효화를 명시한 문장은 본문에서 확인 못 함 · 버전 간 해시 불보장 · 기본 용량 무제한 | 조건부 채택(§ 4 L3·L4 구현 승인 때): 데이터 버전·시드·라이브러리 버전을 인자로 명시해 키에 넣고 `cache_validation_callback` 으로 환경 검사. kit 에는 기각(pickle 키가 문서 지문에 맞지 않음) |
| https://scikit-learn.org/stable/modules/cross_validation.html | 앞 39,930자 원문 · 나머지 미확인 (문서 1.10.0) | "it is safer to use a time-series aware cross-validation scheme" · "knowledge about the test set can “leak” into the model and evaluation metrics" · "A Pipeline makes it easier to compose estimators, providing this behavior under cross-validation" | scikit-learn 1.8.0(문서보다 낮음) | TimeSeriesSplit·permutation_test_score 세부는 원문 미확인 | 조건부 채택(LottoClaude 확인 뒤): 시간 순서 분할·파이프라인 안 전처리. 버전 차이는 적용 전 1.8.0 문서로 재확인 |
| https://scikit-learn.org/stable/computing/parallelism.html | 전체 읽음 (문서 1.10.0) | "It is generally recommended to avoid using significantly more processes or threads than the number of CPUs on a machine." · "When joblib is configured to use the threading backend, there is no mechanism to avoid oversubscriptions" | scikit-learn 1.8.0 · threadpoolctl 3.6.0 | kit 은 `repair_sandbox.py:416` 로 RAM·CPU 기준 동시 수를 정함 | 조건부 채택(LottoClaude): `n_jobs × BLAS 스레드` 가 코어 수를 넘지 않게 · 기존 자원 판정 재사용 |

부분 읽기 3건(prompt-caching·vision·cross_validation)의 미확인 구간은 «검색만 본 것»과 같게 취급한다. 구현 전 해당 절을 다시 읽어 `independent_verifier.py external-evidence` 로 기록한다(이번에는 상태 파일을 쓰지 않았다).

---

## 6. 개선 후보 우선순위

절감 수치는 14일 실측을 분모로 한 상한 또는 [추정]이며 합격 조건이 아니다.

| 순위 | 후보 | 얹는 곳(기존) | 예상 절감 | 비용 | 품질 위험 | 끄는 방법 |
|---|---|---|---|---|---|---|
| 1 | **대기 방식 정리** — 백그라운드 알림마다 새 턴이 서지 않게, 기다릴 조건을 한 번의 대기로 묶고 알림 턴의 답을 짧게 | `request-ledger.independent_next` · Stop 게이트의 백그라운드 대기 판정 · 기존 셸 대기 | 대상 2,829,292,135(57%). 알림당 호출 10.4 → 5 면 약 14억 [추정] | 소 | 완료 감지가 늦어질 수 있음 · 독립 작업 계속 원칙과 충돌 금지 | 환경 변수 1개로 종전 동작 |
| 2 | **작업 경계에서 문맥 줄이기** — 종결·push 직후 인계 기록을 남기고 새 문맥으로 시작하도록 권고(강제 아님) · 압축 뒤 복구 주입에 크기 상한 | `auto-save-next-actions.py` · `resume-last-24h.py` · `context-usage-pct.py` | 순번 2001 이상 평균 문맥 440,942 → 300,000 이면 약 8.7억 [추정] | 소~중 | 앞 맥락 손실 · «작업 미루기 금지» 규칙과 충돌 금지(작업 중에는 발동 안 함) | 권고 문구 끄기 · 상한 값 0 = 무제한 |
| 3 | **Stop 되먹임 줄이기** — 같은 사유 반복 문구 축약, 한 번에 판정 가능한 것은 한 번에 | `hooks/stop-request-ledger-gate.sh` · `_gate_loop_exceeded` | 상한 608,476,940(12.2%) | 소 | 미완료를 놓치면 거짓 종료 → 판정 로직은 그대로, 문구·횟수만 | 종전 문구로 복귀 |
| 4 | **문맥에 들어오는 글 줄이기** — 훅 주입은 내용 해시가 직전과 같으면 생략 · 긴 명령 출력은 요약+파일 경로 · WebFetch 는 서브에이전트 경유 · 같은 파일 재읽기 전에 변경 여부 안내 | `hooks/prompt-dispatch.py` · `hooks/tool-dispatch.py` · `execution-contract § 7` | 직접 글 약 370만 자 + Bash 1,268만 자가 이후 모든 호출에서 재전송됨 → 토큰 환산 UNKNOWN | 중 | 필요한 출력이 잘려 오판 · 규칙 주입 누락 | 훅별 환경 변수 · 원문은 파일로 항상 보존 |
| 5 | **토큰 관측 확장** — 턴 시작 원인·도구별 문자 수·서브에이전트 귀속·원장 번호를 기존 세션 DB 에 열로 추가, 단가표 보정 | `session-history-db.py:79`·`:216` · `lib/pricing.py` · `statusline_context.py:1160` | 직접 절감 0 · 1~4·6 의 전후 측정 전제 | 소 | 없음(읽기 전용 적재) | 적재 건너뛰기 |
| 6 | 문서·디자인 증분 검토(3.2) | `verify-office-package.py` · `verify-docx-visual.py` · `design-gate.py` · Resume 원장 형식 | UNKNOWN(문서 Agent 세션 기록 없음) · 반복당 Read 장수 n → k | 중 | 간접 영향 누락 → 의존 확대·최종 전체 검토로 방어 | `--full` 강제 전체 |
| 7 | LottoClaude 로컬 계산 재사용·실험 지문·모델 호출 관측(4.3 L1~L5) | LottoClaude 기존 함수(위치는 로컬 상세본) | 모델 토큰 직접 절감은 0 에 가깝다 — 분석 경로가 전부 로컬 계산(4.1 [확인·정적]). 계산 시간 절감은 [추정] · 토큰 실측은 UNKNOWN | 소(L1·L3·L5) ~ 중(L2·L4) | 낡은 집계·잘못된 동일 판정 → 데이터·상태 지문, 불확실하면 재계산 | 후보별 기본값 = 종전 동작 |

### 6.1 검증 계획 (후보 공통)

- **기준선**: 같은 작업·같은 모델·같은 추론 수준으로 개선 전 3회 이상. 지표 = 작업 완료당 토큰, 시간당 토큰, 입력·출력·캐시별, 호출 수, 이미지 장수, 전체·재작업 시간, CPU·RAM·디스크(`repair_sandbox` 측정값 재사용).
- **콜드/웜 분리**: 캐시 없는 첫 실행과 직후 반복 실행을 따로 기록. 1시간 유휴 뒤 재실행도 1회.
- **동등성**: 증분 실행 결과(판정·산출물 해시·검토 기록)를 강제 전체 실행과 대조. 다르면 불합격.
- **반례**: ① 지문·검토 기록 파일 손상(잘림·형식 오류) ② 데이터 변경 ③ 공통 스타일·마스터·테마 변경 ④ 검토 모델·기준 버전 변경 ⑤ 렌더러·글꼴·라이브러리 버전 변경 ⑥ 중간 실패 뒤 재시작 ⑦ 두 세션 동시 실행 ⑧ 미지원 형식·도구 없음. 모든 경우 기대 동작 = 전체 실행으로 복귀하고 사유 기록.
- **역검증**: 검사기마다 위반 주입(바뀐 쪽을 «안 바뀜»으로 표시)이 잡히는지 확인.
- **판정**: 절감률을 합격선으로 두지 않는다. 품질 저하·시험 누락·증거 손실이 1건이라도 있으면 그 최적화를 끈다.

---

## 7. 개선 전후 구조와 데이터 흐름

```mermaid
flowchart TB
  subgraph 지금
    U1[사용자 입력 900건] --> T1[턴]
    N1[백그라운드 알림 698건] --> T1
    S1[Stop 되먹임 564건] --> T1
    T1 --> C1["호출 14,125회 × 문맥 평균 366,219"]
    H1[훅 주입 · 도구 출력 전문] --> C1
    C1 --> R1[세션 기록 jsonl]
    R1 -.임시 스크립트로만 분해.-> O1[관측]
  end
  subgraph 개선 후
    U2[사용자 입력] --> T2[턴]
    N2["알림 — 조건 묶음 대기"] --> T2
    S2["Stop 되먹임 — 축약"] --> T2
    T2 --> C2[호출 수 감소 × 문맥 축소]
    H2["훅 주입 — 같으면 생략 / 출력 — 요약+파일"] --> C2
    C2 --> R2[세션 기록 jsonl]
    R2 --> D2["세션 DB(기존) — 시작 원인·도구 문자 수·원장 번호 열"]
    D2 --> O2[전후 비교 · 상태줄]
    D2 --> A2[자원 판정에 토큰 축 추가]
  end
```

```mermaid
flowchart LR
  P[문서 패키지] --> F["파트 지문 + 관계 그래프<br/>(verify-office-package 확장)"]
  P --> RN[렌더 · 캡처 — 항상 전부]
  RN --> PH[쪽 PNG SHA]
  F --> DEP{공통 파트 변경?}
  DEP -->|예| ALL[전 쪽 재검토]
  DEP -->|아니오| CMP[검토 기록과 SHA 대조]
  PH --> CMP
  CMP --> Q[재검토 대상 k쪽 + 이웃 쪽]
  Q --> V[모델 육안 판독]
  ALL --> V
  V --> J[검토 기록 JSON]
  J --> FIN[종결 직전 전 쪽 강제 검토 + 독립 검토]
```

---

## 8. 복구 전략

- 모든 후보는 기본 꺼짐으로 넣고 환경 변수·설정 1곳으로 켠다. 끄면 지금 동작과 같아야 한다(동등성 시험으로 증명).
- 재사용 판정이 조금이라도 불확실하면(지문 없음·손상·버전 불일치·읽기 오류) 전체 실행. 조용히 추측으로 건너뛰지 않고 사유를 기록한다.
- 캐시·지문 파일은 지워도 되는 파생물로만 둔다. 원본 증거(검토 기록·원장·세션 기록)는 최적화가 건드리지 않는다.
- 출력 요약은 원문을 파일로 먼저 저장한 뒤에만 한다.
- 켠 뒤 품질 저하·시험 누락·증거 손실이 관측되면 그 후보만 끄고 `recurrence-tracker.py` 에 기록, 원인 분석 전에는 다시 켜지 않는다.
- 공통 SDK 로 올린 뒤 대상 프로젝트에서 문제가 나면 대상의 고정 파일(`kit-merge-pin.txt`) 방식으로 그 대상만 제외한다.

## 9. 단계별 개발 순서

| 단계 | 내용 | 상태 |
|---|---|---|
| 1 | 최신 소스·토큰 소비 원인 분석 | 이 문서 § 1~4 (LottoClaude 소스는 정적 대조 완료 · LottoClaude·문서 Agent 세션 토큰은 UNKNOWN) |
| 2 | 기존 기능 재사용 지도·공통 설계 | § 2 · § 6 · § 7 |
| 3 | 문서·디자인, 데이터 분석 특화 설계 | § 3 완료 · § 4 소스 근거로 보완(커밋 `610a5cf0` · 실행 실측은 미착수) |
| 4 | 공식 자료·적용 가능성 | § 5 (부분 읽기 3건 재확인 필요) |
| 5 | 후보별 우선순위·비용·효과·위험 | § 6 |
| 6 | 승인 후 격리 PoC·전후 실측 | 미착수 — 후보 5(관측) → 1 → 3 → 4 → 2 → 6 순 권장 |
| 7 | 독립 검증 후 기존 SDK 최소 확장 | 미착수 |
| 8 | 프로젝트별 호환 검증·전파 | 미착수 — R375 종결 뒤 |

설계 완료는 구현 완료가 아니다. 6단계 이후는 R375 종결과 사용자 승인 전에는 시작하지 않는다.
