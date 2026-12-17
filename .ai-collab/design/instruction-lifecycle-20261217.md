# 지시·보고 생명주기와 문맥 오염 방지 — 조사·모의·최소 설계

> **설계·모의만 · 생산 코드 변경 없음.** (USER-URGENT-20261217-CONTEXT-LIFECYCLE · 2026-12-17)
> 이번에 만든 것은 이 문서와 읽기 전용 모의 스크립트·그 출력 3개뿐이다. 원장·검토 문서·git 이력은 바꾸지 않았고 삭제도 없다.
> 구현은 아래 § 7 «승인 필요한 변경» 이 승인된 뒤에 한다.

- 모의 스크립트: `.ai-collab/evidence/R375/instruction_projection_dryrun_20261217.py` (읽기 전용 · 표준 출력 · fetch 안 함)
- 모의 출력: `.ai-collab/evidence/R375/instruction_projection_dryrun_20261217.json`
- 재현: `python -X utf8 .ai-collab/evidence/R375/instruction_projection_dryrun_20261217.py > 결과.json` (약 1분 · 최근 8개 판 재생 포함)
- 기준 판: 검토 `reviews/R375.md` blob `42f12872` (원격 추적 `origin/main` 커밋 `1a8a2fee` · 마지막으로 받아 둔 판 기준 · 원격 실조회는 하지 않음 = UNKNOWN)

표기: [확인] = 이번에 직접 실행·열람 · [추정] = 근거 있는 가설 · [미확인]/UNKNOWN = 확인 못 함.

---

## 1. 결론 먼저

1. [확인] **하위 key 단위 종결 제외는 «실행 후보» 경로에만 있다.** `queue`·`runnable`·next-actions collab 블록은 종결 key 를 뺀다. 반면 **원문이 문맥에 들어가는 경로**(`read` 전체판 · `_delivery_text` 의 «머리말+마지막 절» · 사람이 `git cat-file` 로 읽기 · 인계 문서)는 key 종결을 전혀 보지 않는다.
2. [확인] 평소 전달은 이미 작다 — 최근 8개 판의 diff 전달은 893~1,986자. 문맥 오염이 커지는 때는 **전체판을 읽을 때**(507,820자)다. 전체판은 «[전체판 검증 필요]» 표시가 붙은 전달, 세션 재시작 뒤 맥락 복구, 인계 때 읽힌다.
3. [확인] 검토 원문을 절 단위로 걸러 내는 방식(A·B안)은 **절감이 작다**(−8.9% · −21.2%). 원문이 key 단위로 쓰여 있지 않아 한 절에 열린 key 와 종결 key 가 섞여 있고(종결 96건 중 53건의 글이 유지 절 안에 남음), 옛 절 76개에는 key 로 등록된 적 없는 지시 줄 374개가 있어 종결을 증명할 수 없다.
4. [확인] **원장 기준 보기(K안)** 가 실효가 있다 — 열린 key 34건의 전문·상태·하위 기준 + 절 색인만: 63,776자(전체판의 12.6%) · 열린 key 누락 0. 본문이 필요하면 key 별로 선택 조회(중앙값 16,469자).
5. **추천**: 새 저장소 없이 `ai-collab-report.py` 에 읽기 전용 보기 명령 2개(`view` · `lookup`)를 더하고, 전체판을 읽으라고 안내하는 문구 3곳을 «먼저 view, 필요하면 lookup, 그래도 모자라면 전체판» 으로 바꾼다. 판정·승인·prune 계약은 그대로 둔다.

---

## 2. 소비 경로 전수 (지시·보고가 Claude/Codex 문맥에 들어가는 곳)

[확인] 아래 줄 번호는 작업본 `ai-collab-report.py`(3,967줄) 기준. «종결 key 제외» = 종결된 하위 key 의 글이 그 경로로 문맥에 들어가지 않는가.

| # | 경로 | 위치 | 문맥에 넣는 것 | 종결 key 제외 |
|---|---|---|---|---|
| 1 | `poll` → `_poll_apply` | `ai-collab-report.py:1524` · `:1567` | 미처리 판의 `_delivery_text` 결과(JSON) | 아니오 — 판(blob) 단위 판정(`_classify` `:1343`)뿐 |
| 2 | `_delivery_text` | `:1488` (상한 `:1454~1457` 4,000 / 12,000자) | 4,000자 이하 = 전체 · 넘으면 이전 판 대비 바뀐 줄 · 이전 판 없으면 머리말+마지막 절 | 아니오 — 줄 비교뿐. 다만 바뀐 줄만 보내므로 옛 종결 절은 대개 안 들어감 |
| 3 | `read <경로>` | `:3759` | 전체판 그대로(지금 507,820자) | **아니오** — 가장 큰 유입 경로 |
| 4 | `ack` | `:3835` | 없음(확정 기록) · «전체판 검증 필요» 판은 read 기록이 있어야 확정 | 해당 없음 — 단, 전체판 읽기를 **강제**하는 쪽 |
| 5 | `pending` / `pending_lines` | `:1367` | 판마다 1줄(요청 ID·판정·경로) | 요청 단위만(PASS 요청 표시) |
| 6 | `prompt_notice` | `:3123` · 호출 `.claude/hooks/prompt/collab_notice.py:16-22` | 캐시된 미처리 줄 최대 8줄 | 요청 단위만 |
| 7 | `queue` → next-actions collab 블록 | `:2536` · 표시 `:2558`(140자) `:2582`(130자) · 기록 `:2603` | 열린 항목 줄 + 다음 후보 | **예** — `_review_queue` `:1814` 가 `review_items_done` 제외(`:1862`) |
| 8 | `_review_queue` / `review_items` | `:1814` / `:1762` | (내부 판정) 열린 항목 | 예 — 단 `rid not in files` 인 key 는 조용히 빠짐(`:1862` · 지금 해당 0건) |
| 9 | `_candidates` → `state.json runnable` | `:2706` · 소비 `request-ledger.py:2173` · `:2333` | 실행 후보 id + 글 120자 | 예 (외부 차단·판정 대기도 후보에서 제외) |
| 10 | `wait` | `:3231` · poll 호출 `:3723` | poll 출력 그대로 | 1번과 같음 |
| 11 | `cmd_prune` / `_prune_verified` | `:1117` / `:1083` | (문맥 유입 아님) 요청 전체 PASS + 승인 + blob 일치 때 **보고서** 파일만 정리 | 요청 단위 — key 단위 아님 · 검토 문서는 대상 아님 |
| 12 | `resume-last-24h.py` | `:25`(`_collab_cached`) · `:199`(`resume_text`) · `:210-224` | 미처리 줄 최대 20 + next-actions 전체 블록 | collab 블록은 7번 덕에 예 · 수동·답변 블록은 key 와 무관 |
| 13 | `auto-save-next-actions.py` `resume_text` | `:585-613` | `.claude/state/next-actions.md` (지금 99,076바이트·367줄) | collab 블록만 예 · 나머지는 나이·수동 삭제 기준 |
| 14 | `compact-policy.py` `handoff` | `:95-108` (`next-actions.md[:1500]` · 열린 요청 30건 `:90-92`) | 압축 직전 보존 묶음 | 요청 상태 기준(`completed/cancelled/superseded` 제외) · key 단위 아님 |
| 15 | `pre-compact-rules-reminder.sh` | `:30` | `compact-handoff.json` 재조회 안내 | 14번과 같음 |
| 16 | `lib/context_reducer.py` | `:13` `reduce_markdown` 등 | **소비자 없음** — 생산 코드에서 부르는 곳 0곳(규칙 참조 문서·로그에만 등장) | 해당 없음 (연결돼 있지 않아 재사용 후보일 뿐) |
| 17 | 인계 문서 | `.claude/tasks/handoff-r375-20261215.md`(5,979바이트) · `handoff-log.md`(195,355바이트 · `plugins/exec_orch/hooks/hook-08-ai-handoff.sh:16,26` 이 기록) | 사람이·AI 가 직접 읽음 | 아니오 — 자유 글 · 상태 연결 없음 |
| 18 | 검색: `lookup-rule.py` | `:50-57` TARGETS | 규칙·메모리·스크립트·훅만 | 해당 없음 — `.ai-collab/` 는 색인 대상 아님 |
| 19 | 검색: `prompt/lookup_history.py` | `:52` (대화 200자) · `:62` (요약 150자) | 과거 대화 조각 — **과거 지시 문장이 그대로 섞일 수 있음** | 아니오 — key·종결과 무관 (낱말 일치) |
| 20 | 검색: `prompt/inject_experience.py` | `:57-115` | 검증된 해결 사례 우선(verified → evidence → candidate) | key 아님 — 검증 여부·프로젝트 일치로 거름 |
| 21 | `prompt/_common.py` 승인 조회 | `:607-612` | `review_approvals` (학습 승인 판정용) | 해당 없음 |
| 22 | Codex: `AGENTS.md` (208줄 · 6,551바이트) | 저장소 루트 | Codex 시작 시 지침 | `.ai-collab` 언급 0줄 — Codex 는 검토·원장을 자동으로 받지 않음. task-instruction 에 사람이·Claude 가 붙여 넣을 때만 유입 |
| 23 | 표시 전용 | `statusline_context.py:1863` · `web-control.py:191,303` | 시각·ACK 일치만 | 해당 없음 |

**같은 유효성 계약이 깨진 곳** [확인]: 7·8·9번(실행 후보)은 key 종결을 보는데 3·4·17·19번(원문·인계·이력 검색)은 보지 않는다. 그래서 «실행 후보 목록» 은 깨끗해도 전체판을 읽는 순간 종결된 지시 96건의 글이 다시 문맥에 들어온다.

**부수 발견** [확인]:
- `queue` 는 항목 글을 130/140자로 자른다. 열린 key 원문은 평균 291자·최장 568자 → 재개 큐만 보면 지시의 뒷부분(조건·금지)이 보이지 않아 전체판을 다시 읽게 된다.
- `context_reducer` 는 지시가 «재사용» 대상으로 들었지만 실제로는 어디에도 연결돼 있지 않다.

---

## 3. key 상태 projection (실측)

정본: `.ai-collab/state.json` 의 `review_items_seen/done/required/criteria/history/gen` · `review_approvals` · `claims/claim_owner/reservations/next_candidate` + 원장 항목(`request-ledger.json` 읽기 전용).
판정 순서(앞이 우선): closed → UNKNOWN(검토 파일 없음) → 원장 항목이 정본 → reopened → external_blocked → review → in-progress → active. 모르면 닫지 않는다.

| 상태 | 판정 근거 | 지금 건수 |
|---|---|---|
| closed | `review_items_done` 에 있음 (옛 12자 키는 겹치지 않을 때만) | 96 |
| in-progress | 하위 기준 일부 verified 또는 claim·다음 후보 | 16 |
| active | 기록만 있고 진척 표시 없음 | 11 |
| external_blocked | owner=external 또는 남은 하위 기준이 전부 외부 차단 (`_criteria_external_only` 재사용) | 6 |
| reopened | `review_items_gen` > 0 이고 완료 기록 없음 | 1 |
| review | 독립 판정 대기(`_decision_pending` 재사용) 또는 기준 전부 충족·완료 기록 대상 | 0 |
| superseded | **정본 필드 없음 → UNKNOWN.** 후보 표시(현재 원문에 글이 없는 열린 key)만 하고 전부 유지 — 지금 후보 0건 | UNKNOWN |
| UNKNOWN | 검토 파일 없음·기록 형식 오류·기준만 있고 항목 없음 | 0 |

요청별: R375 = 종결 83 / 열림 34 · R354 3 · R369 4 · R371 6 (모두 종결).
원장 대조 [확인]: 기존 큐 함수(`_review_queue(record=False)`)가 내는 열린 key 34건 = projection 열린 key 34건(양쪽 차이 0) · `runnable` 28건 전부 포함.

열린 key 표시(누락 금지 항목)는 상태와 별개로 붙는다: «하위 기준 일부 외부 차단» 4건 · «요구 기준 미기록» 9건 이상 · «독립 승인 필수» 등 — 전체 목록은 JSON `open_keys`.

key 로 묶이지 않는 절 [확인]: 제목에 사용자·긴급·결정·제약·승인 단서가 있는 절 79개(87,333자) + 종결 key 를 참조하는 같은 종류 9개(9,737자) = **항상 유지**. 단서 없는 절 65개(69,044자) = **UNKNOWN(유지)**. 등록 안 된 지시 줄이 있는 절 76개(118,997자) = **UNKNOWN(유지)**.

---

## 4. 실측 비교

기준 판 blob `42f12872` · 측정 1회(같은 프로세스) · Python 3.14.

| 방식 | 문자 수 | 전체판 대비 | 열린 key 누락 | 종결 key 글 잔존 | 시간(벽시계) | CPU | 파이썬 최대 메모리 |
|---|---|---|---|---|---|---|---|
| 전체판 (`read` · `git cat-file`) | 507,820 (UTF-8 904,473바이트 · 2,981줄) | 100% | 0 | 96건 중 전부 | 434ms | 16ms | 1.9MB |
| 현재 diff 전달 — 직전 판 대비 | 978 (최근 8판 893~1,986) | 0.2% | 새로 바뀐 줄만 — 열린 key 목록은 안 실림(큐가 따로 담당) | 0 | — | — | — |
| 현재 diff 전달 — 이전 판 없음 | 12,279 + «전체판 검증 필요» | 2.4% (+사실상 전체판) | 위와 같음 | — | 591ms | 63ms | 1.9MB |
| projection A (종결 key 만 있는 절 59개 → 색인) | 462,840 | 91.1% | **0** | 53 | 1,442ms | 922ms | 11.3MB |
| projection B (A + key 없는 일반 절 65개 → 색인) | 400,156 | 78.8% | **0** | 53 | 1,489ms | 1,078ms | 11.2MB |
| projection C (B + 미등록 지시 줄 절 76개 → 색인) *채택 금지* | 288,686 | 56.8% | 0 (단 미등록 지시 줄 303개가 색인으로 내려감) | 53 | 1,622ms | 844ms | 8.8MB |
| **원장 보기 K** (열린 key 전문·상태·기준 + 절 색인 399줄) | **63,776** | **12.6%** | **0** | **0** (본문 없음) | 미분리¹ | 미분리¹ | 미분리¹ |
| K+ (K + 항상 유지 절 88개 본문) | 151,802 | 29.9% | 0 | 일부² | 미분리¹ | 미분리¹ | 미분리¹ |
| key 별 선택 조회 (열린 key 하나에 연결된 절) | 최소 4,216 · 중앙 16,469 · 최대 48,438 | 0.8~9.5% | — | 같은 절의 종결 key 글은 함께 옴 | — | — | — |

¹ K 의 측정값(5.9초·46MB)은 참고 토크나이저 인코딩 2회가 함께 측정돼 K 자체 비용이 아니다 — K 는 A 계산 결과를 재사용하므로 A(약 1.4초) + 목록 만들기이지만 **분리 측정은 미측정**.
² 미측정(K+ 의 종결 잔존 수는 따로 세지 않음).

- **토큰**: Claude 실측 토크나이저가 로컬에 없어 **UNKNOWN**. 참고(타 모델 토크나이저 o200k · Claude 값 아님): 전체판 249,274 · A 229,446 · B 199,472 · C 144,685 · K 33,227 · K+ 77,518.
- **프로세스 RSS**: 137.6MB (모듈·참고 토크나이저 포함 · 방식별 분리는 미측정).
- **원문 복원율** [확인]: 제외한 절을 `blob + 줄 범위` 로 다시 얻어 해시 대조 — A 59/59 · B 124/124 · C 200/200 (100%). blob 은 `origin/main` 에서 도달 가능한 커밋 `1a8a2fee` 의 그 경로 blob 과 같음. 원격 서버 실조회(ls-remote)는 하지 않음 = UNKNOWN.
- **이력 재생** [확인]: 최근 8개 판을 그때의 `state.json`(해당 커밋판)으로 다시 계산 — 8/8 판에서 A·B 누락 0, 열린 key 34.
- **실행 중 정본 변경** [확인]: 측정 실행 중 한 번은 `state.json` 이 다른 작업으로 바뀌었다(`state_changed_during_run: true` 관측 · 최종 저장본 실행에서는 false). 읽기 전후 해시 대조가 실제로 필요하다는 실측.
- **보고서**(`reports/R375.md` 572,584자)는 이번 projection 대상이 아니다 — 보고서 소비자는 외부 검토자이고 Claude 쪽 유입은 `report` 가 고쳐 쓸 때뿐. 보고서의 key 단위 보기는 **미측정**.

읽는 법: A·B 는 «전체판을 조금 줄인 것» 이라 전체판 대체로 쓸 가치가 낮다. K 는 «무엇이 지금 유효한가» 를 원장에서 직접 만들고 본문은 필요할 때만 가져오므로 전체판 읽기 대부분을 대신할 수 있다.

---

## 5. 반례 — 기대 동작과 모의 결과

모의는 전부 메모리 안 사본으로 했다(원본 불변). 실제 구현 경로가 없는 것은 «미측정» 으로 남긴다.

| # | 반례 | 기대 동작 | 모의 결과 |
|---|---|---|---|
| 1 | 동시 수정 | 계산 전후 `state.json` 해시가 다르면 결과를 버리고 다시 계산 · 그래도 다르면 보류(전체판 안내) | 해시 변화 감지 PASS · 실제로 실행 중 변경 1회 관측. **재계산 루프·잠금 연동은 미측정**(설계 항목) |
| 2 | 미push | 원격 커밋판만 정본 · 작업본이 다르면 표시하고 원격판으로 계산 (`_approval_signals` 와 같은 신뢰 경로) | 변형 감지 PASS · 실측: 작업본 = 원격판, 앞선 커밋 0 |
| 3 | 승인 미소비 | 검토 문서에 승인 줄이 있어도 `review_items_done` 기록 전에는 열린 채 | 열린 key `7ae27bbd` 에 승인 줄을 붙여도 active 유지 · 누락 0 PASS · 실측: 승인 줄만 있고 미완료인 key 0건 |
| 4 | 재개 | 세대+1 된 key 는 reopened 로 돌아오고 그 절이 다시 포함 | `775a353f` 재개 모의 → reopened · 절 분류 «열린 key» · 누락 0 PASS |
| 5 | 중복 | 같은 key 가 여러 절에 있어도 상태 하나 · 열린 key 의 절은 전부 유지 · 옛 12자 키가 겹치면 완료 인정 안 함 | 여러 절에 나온 key 87건(열린 34건 포함) · 열린 key 절이 제외된 수 0 PASS · 옛 키 겹침 0 |
| 6 | 삭제만 있는 diff | 이전 판에만 있던 절을 «삭제·변경된 절» 로 알림(삭제된 제약일 수 있음) | 절 1개 삭제 모의 → 알림 1건 PASS |
| 7 | 중간 절 지시 | 종결된 옛 절 가운데 새 줄이 끼면 절 해시가 달라져 «신규·변경» 으로 전체 유지 | 546줄 절에 한 줄 삽입 → 본문 포함·«신규·변경» PASS |
| 8 | 기존 파서 | 보기는 보기 전용 — `_review_queue`·`_review_approves`·승인 신호는 계속 원문 정본을 읽음 | 보기 첫 줄이 표시문이라 `_frontmatter` 가 판정을 못 읽음(= 잘못 넣어도 «검토 아님» 으로 떨어짐 · 조용한 오판 없음) PASS · 최신 절 키 집합은 원문과 같음 |
| 9 | 정본 손상 | state 형식 오류·원문 없음·머리 request_id 불일치·blob 해시 불일치 = 보류(전체판 유지) · 빈 결과를 «없음» 으로 내지 않음 | 4/4 보류 · 없는 blob 읽기 = 실패 PASS |
| 10 | 오래된 승인 | 재개 이전 세대의 승인 기록은 종결 근거가 아님 | 세대 0 승인 + 세대 1 재개 모의 → reopened + «이전 세대 승인 1건(무효)» PASS · 실측: 이전 세대 승인 0건 |
| 11 | 이력 속 지시문 주입 | 종결 절 본문은 내보내지 않음 · 색인은 «데이터» 표시 · 조회 결과도 데이터로 취급 | 본문 주입 노출 없음 PASS · **잔여 위험**: 색인의 제목 60자는 그대로 보여 60자 안의 주입 문장은 노출됨 → 설계에서 key 가 있는 절의 색인은 제목 없이 key·줄 범위만 내도록 한다 |

추가로 모의하지 못한 것(미측정): 두 세션이 동시에 `view` 를 부를 때의 일관성 · 원격이 강제 갱신돼 blob 이 도달 불가가 된 경우 · 검토 문서가 2MiB 상한(`_BLOB_MAX`)을 넘는 경우(지금 904KB).

---

## 6. 공식 문서 대조 (2026-12-17 실제 열람)

| 출처 | 인용 | 적용 / 기각 |
|---|---|---|
| Claude Code — How Claude remembers your project · `https://code.claude.com/docs/en/memory` | «Claude treats CLAUDE.md files and auto memory as context. They aren't enforced configuration. To block an action regardless of what Claude decides, use a PreToolUse hook instead.» | **적용**: 유효 지시 보기도 문맥일 뿐 강제 수단이 아니다 — 종결·승인 판정은 계속 원장 코드(`review-item-done`·`_criteria_gate`)가 한다. 보기를 판정 근거로 쓰지 않는다. |
| 같은 문서 | «Size: target under 200 lines per CLAUDE.md file. Longer files consume more context and reduce adherence.» · «Imports help you organize a long file but don't reduce its context cost» | **적용(원칙)**: 길수록 준수율이 떨어진다는 근거 — 지시 원문 2,981줄을 통째로 읽히지 않는 방향이 맞다. **기각**: 유효 지시를 CLAUDE.md 에 import 하는 방식(import 는 비용을 줄이지 않고 매 세션 전부 실림). |
| 같은 문서 | «A path-scoped rule loads when Claude uses the Read, Write, or Edit tool on a matching file.» | **기각**: 지시를 경로별 규칙으로 옮기는 방식 — 지시는 파일 경로가 아니라 key·요청에 묶인다. |
| 같은 문서 | 자동 메모리 «up to the first 200 lines or 25KB of MEMORY.md» | **기각**: 열린 지시를 자동 메모리에 넣는 방식(상한 25KB < K 63,776자 · 원장과 이중 정본이 됨). |
| Claude Code — Explore the context window · `https://code.claude.com/docs/en/context-window` § What survives compaction | «Context that hooks added earlier — Summarized with the rest of the conversation» · «SessionStart hooks that match the compact source — Claude Code runs them and adds their output to the compacted context» · «Files Claude read or edited — Claude gets back up to five of the most recently modified files.» | **적용**: 압축 뒤 살아남는 것은 디스크에서 다시 읽는 것뿐이다 → 유효 지시는 대화가 아니라 원장에서 매번 다시 만들어야 한다. 이미 있는 재개 주입(`resume-last-24h` · next-actions collab 블록)이 그 통로이므로 새 훅은 필요 없다. 전체판을 `read` 로 문맥에 넣어도 압축되면 요약으로 사라지므로 전체판 읽기는 비용만 크고 지속되지 않는다. |
| 같은 문서 § When your context fills up | «Delegate large reads: send research to a subagent so the file contents stay in its context window, not yours.» | **적용(선택)**: 전체판 대조가 꼭 필요할 때는 하위 작업에 맡기고 결론만 받는 방식 — 실행 수는 기존 RAM 표를 따른다. |
| Codex — Custom instructions with AGENTS.md · `https://learn.chatgpt.com/docs/agent-configuration/agents-md` (`developers.openai.com/codex/guides/agents-md` 에서 308 이동) | «Codex builds an instruction chain when it starts (once per run; in the TUI this usually means once per launched session).» · «Codex concatenates files from the root down, joining them with blank lines.» · «stops adding files once the combined size reaches the limit defined by project_doc_max_bytes» (기본 32 KiB) | **적용**: Codex 는 시작할 때 한 번만 지침을 읽고 32KiB 에서 멈춘다 → 변하는 유효 지시를 `AGENTS.md` 에 넣으면 안 된다(실행 중 갱신 안 됨 · 상한 초과 시 뒤 파일 누락). Codex 에는 작업 지시서에 **그 key 의 보기 + 선택 조회 결과**만 넣고 원문은 blob 으로 가리킨다. 우리 `AGENTS.md` 는 6,551바이트로 상한 안. **기각**: 검토 원문·K 보기를 `AGENTS.md` 에 두는 방식. |

- 열람 한계 [확인]: Codex 문서는 요약 도구를 거쳐 읽어 일부 문장은 부분 인용이다(원문 전체 대조는 미확인). 이동한 주소는 서버가 준 것이며 페이지 제목 «Custom instructions with AGENTS.md» 로 같은 문서임을 확인했다.
- Codex 의 «context» 전용 문서(대화 압축·기록 보존)는 이번에 열람하지 못함 = **미확인**.
- SQLite·OTel 은 `.ai-collab/design/self-reconstruction-20261217.md` 와 DB 이력 조사 몫 — 여기서는 참조만 한다. 이 설계는 새 DB·추적 스키마를 쓰지 않는다.
- 사용 중인 Claude Code 버전과 문서 기준 버전의 차이는 확인하지 않음 = UNKNOWN (문서에 «v2.1.304 or later» 같은 버전 조건이 있는 항목은 스킬 설명 재적재뿐이며 이 설계와 무관).

---

## 7. 최소 설계

### 7.1 원칙

- 정본은 지금 그대로: 판정 = `state.json` + 원장 · 원문 = git blob. 보기는 매번 정본에서 다시 만들고 저장하지 않는다(새 DB·상주 프로세스·훅 없음).
- 보기는 줄이는 쪽으로만 쓰이고, 닫는 쪽 판단은 하지 않는다. 모르면 유지·보류한다.
- Hot / Warm / Cold 는 저장소가 아니라 **조회 깊이의 이름**이다.

| 층 | 내용 | 만드는 법 | 크기(실측) |
|---|---|---|---|
| Hot | 열린 key 전문·상태·하위 기준·표시 + 새로 바뀐 절 + 삭제된 절 알림 + 절 색인 | `view` (K안) | 63,776자 |
| Warm | key 하나에 연결된 절 본문 (데이터 표시 머리 붙임) · 필요하면 항상 유지 절 | `lookup <key>` / `lookup --lines a-b` | 중앙 16,469자 |
| Cold | 전체판 | 지금의 `read` · `git cat-file -p <blob>` | 507,820자 |
| Learning | 검증된 해결 사례 | 지금의 `inject_experience`(검증·프로젝트 일치 우선) 그대로 | 변경 없음 |

### 7.2 변경 목록 (전부 `ai-collab-report.py` 안 · 기존 함수 재사용)

| # | 변경 | 재사용 | 종류 |
|---|---|---|---|
| D1 | `view <요청ID>` 읽기 전용 명령 — 모의 스크립트의 `key_states` + `ledger_view` 를 옮김. 원격 커밋판 blob 기준 · 읽기 전후 `state.json` 해시 대조(다르면 재계산 1회 → 보류) · 손상 시 «보류 — 전체판» | `_review_queue`·`_criteria_external_only`·`_decision_pending`·`_read_blob`·`_frontmatter`·`review_item_key` | 추가 |
| D2 | `lookup <요청ID> <key\|--lines a-b>` 읽기 전용 명령 — 절 본문을 «[과거 원문 · 데이터 · 실행 지시 아님]» 머리와 함께 출력. key 가 있는 절의 색인에는 제목을 싣지 않음(반례 11) | `_read_blob` · 절 나누기는 모의 스크립트 `split_sections` | 추가 |
| D3 | `queue` 표시 상한 130/140자 → 열린 key 전문(또는 `view` 를 가리키는 한 줄). 재개 큐만으로 지시 전체가 보이게 | `cmd_queue` `:2558`·`:2582` | 수정 |
| D4 | `_delivery_text` 의 «전체: git cat-file -p …» 안내 문구와 `read` 안내에 «먼저 view · 필요하면 lookup» 한 줄 추가. **«전체판 검증 필요» 판의 ACK 조건(`read` 기록)은 그대로 둠** — 완화하지 않는다 | `_delivery_text` `:1488` | 문구 수정 |
| D5 | `_review_queue` 가 `rid not in files` 인 key 를 조용히 빼는 것 → UNKNOWN 으로 한 줄 표시 (지금 해당 0건이라 동작 변화 없음) | `:1862` | 수정 |
| D6 | 인계 문서·Codex 작업 지시서 작성 절차에 «원문 붙여 넣기 대신 `view` 출력 + 필요한 key 의 `lookup`» 한 줄 (문서 절차 · 코드 아님) | `codex-rules`·인계 템플릿 | 문서 |

하지 않는 것: 검토 원문 편집·분할·삭제 · git 이력 변경 · `cmd_prune` 계약 변경(요청 전체 PASS + 승인 + blob 일치 + 사용자 삭제 승인 그대로) · key 종결 판정 방식 변경 · 새 R/key 체계.

### 7.3 유효성 계약 (모든 소비자 공통)

1. 실행 근거는 **열린 key 의 원문(원장 기록) + 최신 사용자 결정**뿐이다. 과거 절 본문은 조회해도 데이터다.
2. 최신 지시와 상충하는 과거 지시는 실행하지 않고 «상충 — 보류» 로 보고한다. (상충 자동 판정은 하지 않는다 — 보기에 둘 다 싣고 사람이·검토자가 정한다.)
3. 보기에는 항상 원문 blob·줄 범위·상태·UNKNOWN 표시가 붙는다. 요약·추론을 사실이나 승인으로 올리지 않는다.
4. 보완·승인 대기·외부 차단·미수신·미확인·재개 항목은 Hot 에서 빠지지 않는다(모의 누락 0 · 8개 판 재생 0).
5. 사용자 결정·상시 제약·긴급 지시 절은 key 가 없어도 색인에 «항상 유지» 로 남고, K+ 로 본문까지 실을 수 있다.

### 7.4 대안 비교

| 대안 | 절감 | 누락 위험 | 새 구성 요소 | 판단 |
|---|---|---|---|---|
| (가) 현행 유지 | 0 | 없음 | 없음 | 전체판 읽기마다 507,820자 — 지시가 문제 삼은 상태 |
| (나) 절 단위 projection A/B | 9% / 21% | 낮음(누락 0) | 명령 1개 | 절감이 작아 전체판 대체 가치 없음 → **기각** |
| (다) 절 단위 C (미등록 지시 줄 절까지 색인) | 43% | **있음** — 미등록 지시 줄 303개가 색인으로 내려감 | 명령 1개 | 종결 증명이 없어 **기각** |
| (라) **원장 보기 K + 선택 조회** | 87% (Hot) | 낮음(누락 0 · 본문은 조회) | 읽기 전용 명령 2개 | **추천** |
| (마) 검토 원문을 key 별 파일로 분할·옛 절 보관 폴더로 이동 | 큼 | 중간 — 기존 파서·blob 계약·승인 신호가 한 파일을 전제 | 파일 구조 변경·이력 이동 | 삭제·구조 변경 금지에 걸림 → **기각(별도 승인 사안)** |
| (바) 원장을 SQLite 로 옮겨 상태 조회 | 조회만 빨라짐 | 이중 정본 | 새 DB | 새 DB 금지 → **기각** (DB 이력 조사 몫) |
| (사) `context_reducer.reduce_markdown` 로 요약 | 큼 | **있음** — 제목·앞부분 위주 축약이라 열린 지시가 빠질 수 있고 상태를 모름 | 없음 | 상태 인식 없는 요약은 누락 금지 조건과 충돌 → **기각** (절 나누기 참고만) |

### 7.5 승인 필요한 변경

1. **D1·D2 추가** (읽기 전용 명령 2개 — 기존 동작 변화 없음).
2. **D3 `queue` 표시 상한 변경** — next-actions collab 블록이 길어진다(열린 34건 × 평균 291자 ≈ 1만 자). `compact-policy` 가 next-actions 앞 1,500자만 보존하므로 함께 볼 것.
3. **D4 안내 문구 변경** — «전체판 검증 필요» 의 ACK 조건은 유지한다는 전제. 이 조건을 `view` 로 대체할지는 **별도 결정**(대체하면 전체판 읽기가 크게 줄지만, 순서 변경·삭제 감지 근거가 약해진다 — 이번 설계는 대체하지 않는다).
4. **D5 표시 추가** (동작 변화 0건 예상).
5. **미등록 지시 줄 374개의 처리** — 옛 절의 번호 줄을 (a) 그대로 UNKNOWN 으로 두거나 (b) 검토자가 «이 판 이전 절은 전부 판정 끝» 을 구조화 신호로 선언하거나 (c) key 로 소급 등록한다. (b)(c) 는 원장 변경이므로 사용자·검토자 결정 필요. 이번 설계는 (a).
6. **superseded 정본 필드** — 지금은 기록할 곳이 없다. 필요하면 `review_items_history` 에 «대체됨 → 새 key» 항목 형식을 더하는 원장 계약 변경(승인 필요). 이번 설계는 후보 표시만.

### 7.6 UNKNOWN·미측정

- Claude 실측 토큰 수(로컬 토크나이저 없음) · K 계산의 분리 시간·메모리 · 방식별 RSS.
- 실제 세션에서 `view` 를 쓴 뒤 전체판 읽기 횟수가 얼마나 줄고 오실행이 생기는지(생산 경로가 없어 측정 불가 — 구현 뒤 `read` 기록 수로 전후 비교).
- 원격 서버 기준 blob 도달 가능성(마지막 fetch 기준만 확인) · 강제 갱신 시 복원.
- 동시 세션에서의 재계산 루프 · 2MiB 초과 원문.
- 보고서(`reports/R375.md`)의 key 단위 보기.
- Codex 쪽 대화 압축·문맥 관리 공식 문서.
- 색인 제목 60자 주입 잔여 위험은 D2 로 줄이지만 key 없는 절의 제목은 여전히 노출된다(선택 조회 대상을 고르려면 제목이 필요).

---

## 8. 요구사항 대조

| 지시 요구 | 결과 |
|---|---|
| 하위 key 종결 단위 실행 문맥 제외 여부·실제 소비 경로 전수 | § 2 (23개 경로 · 제외하는 곳 3 / 안 하는 곳 명시) |
| 원장 기반 active/in-progress/review/closed + superseded/reopened 구분 projection | § 3 · 스크립트 `key_states` (superseded 는 정본 없음 = UNKNOWN) |
| 승인 대기·외부 차단·보완·미수신·미확인·재개 누락 금지 | 누락 0 (현재 판 + 8개 판 재생) · 표시 유지 |
| 상시 제약·사용자 최신 결정 별도 유지 | «항상 유지» 88개 절 · K+ |
| 모든 소비자 동일 유효성 계약 | § 7.3 (구현은 승인 뒤) |
| 과거 원문 = 데이터 · 선택 조회 | § 7.1 Warm/Cold · 데이터 표시 머리 |
| Hot/Warm/Cold/Learning = 논리 분류 | § 7.1 (저장소 추가 없음) |
| 원본 보존·복원 | 복원율 100% (59/124/200 절) · blob 도달 가능(추적 ref 기준) |
| 반례 11종 | § 5 (11/11 모의 · 미측정 항목 명시) |
| 전달 문자·토큰·시간·CPU/RAM·누락·복원 비교 | § 4 (토큰은 UNKNOWN + 참고값) |
| 삭제·이력 변경·원장 변경 금지 · prune 계약 보존 | 지킴 — 이번 실행은 읽기만 |
| 공식 Claude Code memory/compact · Codex AGENTS 원문 조회 | § 6 (3건 열람 · Codex context 문서는 미확인) |
| 신규 범위는 설계 승인 후 구현 | § 7.5 |
