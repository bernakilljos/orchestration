# 개발 누락 원인 증명 — 2026-12-23 (메인 세션 4bcf3257)

> 사용자 지시 (12-23 13:06 KST): «너 제대로 개발 안 하고 있어 · 상으로 너 왜 개발 제대로 안 하는지 증명해서 수정하고 보완하고 누락 방지해».
> 근거 자료: 대화 기록 `~/.claude-personal/projects/C--pjt-orchestration-v1/4bcf3257-….jsonl` (python 으로 queue-operation·attachment·assistant 추출) ·
> `.claude/logs/ledger-raw.jsonl` · `.claude/state/request-ledger.json` · `.ai-collab/state.json` · `.claude/state/regression-gate*.json` · 소스 파일:줄.
> 시각은 KST (기록의 UTC + 9h). 표기: [확인] 직접 관측 · [추정] 근거 있는 가설.

## 1. 사례표

| # | 실기록 (시각·원문) | 원인 (파일:줄·판단) | 같은 종류 오늘 횟수 |
|---|---|---|---|
| 1 | 13:01:51 사용자 «375말고 다른데 있어 … Q01 Q02 Q03 Q04도 언제끝날껀데 Q05 … Q12이것도 해야지» | [확인] `.ai-collab/state.json` runnable 122건 = R375 112 + R354·R340·R344 등 10 · **R791~R803(Q01~Q13) 0건**. 원장 연결 항목 R969~R981(desc `[R791]`…)은 13건 모두 `verification=PARTIAL` · **items 0개** → `ai-collab-report.py:1763` `_open_queue` 가 `unlisted=True` 로 반환 → `:2932` `if unlisted: continue` 로 실행 후보에서 제외. Stop 게이트·next-actions 는 runnable 만 보므로 Q 과제를 한 번도 내밀지 않았다. 12-22 기억(feedback_self_source_defects_when_idle)은 조건이 «후보 0» 인데 후보는 122건이라 발동 조건 자체가 안 맞았다. | 13/13 요청 제외 (12-20 보고 이후 계속) |
| 2 | 13:05:12 응답 «목표 목록 (로드맵) \| 26개 역할» → 13:05:22 사용자 «26개라고? agent가? 또 누락되었네» | [확인] `.ai-collab/post-R375-roadmap.md:19` 제목이 «전문 Agent 확인 목록 (**확정 총수 아님**)» 인데 그 아래 26개 나열을 총수로 보고. 사용자 승인 원문은 `reviews/R375.md:1561` «공통 19 역할 후보 … 도메인 15 후보 … 총 34는 논리적 후보» (+ 이후 추가분). D7(파일 입력 프로토콜 «핵심 줄 인용 먼저»)은 규칙 문서뿐이고 숫자 보고 전에 원문 줄 인용을 강제하는 장치 없음. 응답 표에 줄 인용 0. | 1 (같은 응답에 «46개(추정)·57개» 도 원문 인용 없이 표기) |
| 3 | 12:59:52 «사주 디자인 검증, 로또 agent 40개인가 … 특으로 돌려서 설계하고 상이 받아서 개발을 해» → 13:03:00·13:03:13 하위 에이전트 2회 생성 «대상: kit + **사주·로또 원본 프로젝트(위치 조사)**» → 13:03:14 «이게 아니야 등이야» · 13:04:09 «무슨 원본 프로젝트를 찾아» · 13:04:10 «죽을래» | [확인] 예시 2개(사주·로또)를 전체 범위로 일반화하지 않고 그 두 도메인의 **타 저장소**를 찾게 함 (complete-output.md 「예시 일반화 6단계」 1·5단계 위반). 같은 지시서 에이전트를 14초 간격 2번 생성(설명 «🟡특» → «🔴특 🟡특»). 정정 글 «이게 아니야 등이야»·«하라고 설계»·«그거 설계하라고» 는 원장 분류기가 `unknown/deferred` 로 보류(사례 8) → 정정이 원장에 안 남음. | 13:03~13:06 정정·재지시 글 20건 중 원장 등록 3건(«개발 도 해야지 설계»·«제대로좀 개발해»·«너 자기개선 했다매») |
| 4 | 12:58:23 «관제 57993 같은거 이미지줬자나 왜 그걸로안해?» → 13:05:12 응답 ««관제 57993» 이미지는 이 PC와 저장소에서 찾지 못했습니다. 어디에 있는지 알려 주시면» | [확인] 저장소에 `.ai-collab/design/web-control-reference.svg`·`digital-twin-reference.svg` · `.ai-collab/evidence/R375/web-control-90-{420,1366,1920,first}.png` 존재 · `reviews/R375.md:2272` 가 SVG 참고 이미지를 기준으로 지정. 12:58~13:06 메인 도구 호출 중 이미지 파일을 연 것 0건(문자열 «57993» 검색만) — 파일명이 아니라 숫자로만 찾고 못 찾자 사용자에게 되물음(F3 Zero-touch·D21 «되묻기» 위반). | 되묻기 응답 오늘 24건 (300자+ 응답 135건 중) |
| 5 | R375 보고 9·10·11차 커밋 «부분 인정 요청» (0d192174·08e85b61·98a3f122) · 보고서 `reports/R375.md` «부분 인정해 주세요» 22줄 | [확인] 기억 feedback_report_request_closure_explicitly(«종결해 주세요» 명시)는 오늘 recall 로 25회 주입됐는데도(03:57 UTC 포함) 지켜지지 않음 = 기억은 권고일 뿐 생산 쪽 검사 없음. 소비 쪽 `request-ledger.py:2249` `_CLOSE_REQ_RX` 는 HEAD 판에 «인정» 이 없어 판정 대기 key(8f39808f·37432fa8)를 실행 후보로 재배정. 작업 트리에는 이미 «인정해 주세요» 허용 보정이 있음(미커밋 · 게이트 묶음). G6(`_closure_state_lines` 줄 단위 부정 우선)도 같은 재배정 경로. | «인정 요청» 커밋 6건 · 보고 줄 22 |
| 6 | gate122 (12:52~12:59) `status=blocked` «영향 시험 먼저 단계 실패로 나머지 전체 미실행» · failures = baseline_failures = `test_claude_env_r375.py` 2건 | [확인] 직전 gate 23cbe2a7(09:34~10:09)에서는 같은 시험이 통과, gate122(트리 27fc3377)에서 기준선·현재 모두 실패 = 코드 변화가 아니라 **격리 게이트 TEMP 경로 길이**(시험이 tmp_path 를 projects/<slug> 에 두 번 담아 301자 > 260). 메인 작업 트리에서 손으로 돌리면 17 passed(이번 실측) — 손 실행 조건 ≠ 게이트 조건이라 미리 못 잡음 (execution-contract §5 «게이트와 같은 격리 조건으로 먼저» 미적용). 메인이 13:09 `short_root` 픽스처로 수정·gate123 재실행. | 1 (게이트 1회 = 7분 손실) |
| 7 | 13:04:56 «자꾸 나한테 개떡깥이 보고할래» | [확인] 오늘(12-23 0시~) 300자+ 응답 135건: 길이 중앙 551자·최대 2320 · 8자리 key 중앙 3개·최대 32개 · 설명 없는 key 포함 99건(기억 feedback_explain_ids_in_parentheses 위반) · 첫 줄 결론 2건 · 되묻기 24건. 13:05:12 응답은 사과로 시작 · 틀린 숫자(26) · 사용자에게 자료 위치 요청으로 끝남. | 99/135 |
| 8 | (추가 발견) 13:06:04 사용자 본 지시 «너 제대로 개발 안하고있어.... 상으로 너 왜 … 증명해서 수정하고 보완하고 누락방지해» | [확인] `ledger-raw.jsonl` 에 `status · skipped_non_exec` — `hooks/prompt/ledger_auto_register.py:305~308` 60자 미만이면 «왜» 하나로 status 판정이 실행 동사(수정·보완·개발) 검사(`:320`)보다 먼저 이김 → **원장에 등록 안 됨 → Stop 게이트가 이 지시를 추적 못 함**. 12:57~13:08 사용자 글 34건 중 등록 13 · deferred 14 · status/question/cancel 7. 실기록 전체 2336건 재분류 시 같은 결함 32건. | 오늘 3건 · 누적 32건 |

## 2. 공통 원인 (상위 5)

1. **실행 후보 목록이 R375 만 본다** — 연결 원장 항목 items 0 → unlisted 제외(`ai-collab-report.py:2932`). Stop·next-actions·10분 점검이 모두 이 목록만 따라가 Q01~Q13 13건이 사라짐.
2. **사용자 지시가 원장에 안 올라간다** — 분류기 `_classify` 가 짧은 명령을 «왜·몇·안해» 글자로 조회·취소 처리(32건) · 정정 글은 unknown 보류. 원장에 없으면 n/n 게이트도 없음.
3. **기억은 권고뿐 · 계정마다 갈라짐** — «종결해 주세요» 기억이 25회 주입돼도 위반. 기억 폴더가 ~/.claude(122개)·~/.claude-personal(28개)로 나뉘어 MEMORY.md 자동 로드는 지금 계정 쪽만.
4. **원문·저장소 자료를 열기 전에 숫자·결론을 말한다** — 로드맵 «확정 총수 아님» 을 총수로, 이미지가 있는데 «못 찾음·알려 달라». 숫자 보고 전 원문 줄 인용을 강제하는 장치 없음.
5. **손 실행 조건 ≠ 게이트 조건** — 긴 TEMP 에서만 나는 실패를 게이트에서야 발견 (기준선 실패라도 첫 단계에서 BLOCKED).

## 3. 적용한 수정

| 파일 | 내용 | 역검증 |
|---|---|---|
| `.claude/hooks/prompt/ledger_auto_register.py` (`_classify` 앞 명령형 끝 판정 + 정규식 3개) | 마지막 문장이 명령형(해·해줘·해봐·해야지·하자·돌려·고쳐·방지해)으로 끝나고 실행 동사가 있거나 «하라고·하도록» 으로 끝나면 execute (물음표·«그만해/하지 마/안 해» 끝은 제외) — 조회·취소 판정보다 먼저 | 새 시험 `tests/test_ledger_classify_imperative_20261223.py`: 수정 전 3 fail / 1 pass → 수정 후 4 pass. 실기록 `ledger-raw.jsonl` 5439건(알림 포함) 재분류: 바뀐 것 34건 전부 unknown(14)/status(20)→execute(실행 지시) · 반대 방향 0 · 붙여넣기 종류 판정 변화 0. 기존 계약 시험 18파일 전후 결과는 § 5 |
| 기억 `~/.claude-personal/…/feedback_self_defect_check_10min.md` | 10분 점검 고정 항목 3개(ledger-raw 보류 지시 · runnable 에 R375 외 요청 유무 · 원문 인용·이미지·«종결해 주세요») | (문서) |
| 기억 `~/.claude/…/feedback_self_source_defects_when_idle.md` | 12-23 재발 원인(조건 «후보 0» 불발 · unlisted 제외 · 계정 분리) 추가 | (문서) |
| 기억 신설 `project_memory_split_two_accounts.md` + MEMORY.md 1줄 | 두 계정 기억 분리 실측 | (문서) |

크론 재등록 경로 확인 [확인]: `resume-last-24h.sh` 는 SessionStart 전체(matcher 없음)에 등록 · 지금 `resume-last-24h.py --json` 실행 결과 8299자 중 1253자 위치에 «★ 세션 시작 첫 동작 … CronCreate 23,53 …(30분 설계 검증)» · 1525자 위치에 «CronCreate 7,17,27,37,47,57 …(10분 결함 점검)» 이 주입됨. `.claude/state/next-actions.md` «수동 작업 지시» 는 자동 갱신이 지우지 않음 → 재부팅·compact·clear 뒤에도 주입된다. 한계: 주입은 글 지시라 Claude 가 실행해야 켜짐(강제 아님) · 이 파일은 이 PC 로컬 state.

## 4. 제안만 (게이트 묶음 파일 · 지금 수정 금지)

| # | 파일 | 제안 |
|---|---|---|
| P1 | `ai-collab-report.py:2931-2933` `_candidates` | `unlisted`(items 0) 이면서 PARTIAL·BLOCKED 인 연결 요청을 버리지 말고 «하위 항목 미등록 — 보고서 남은 일 분해 필요» 1건으로 후보에 넣기 (P 순위는 요청 글 P\d · 없으면 10). 반례: 승인 대기·pruned·completed 는 그대로 제외. 데이터 보정은 지금도 가능: `python .claude/scripts/request-ledger.py item-add R969 "<R796 남은 일>"` … R981 까지(보고서 `reports/R79x.md` 남은 일 절에서) — 다른 에이전트가 Q01_Q13_reclass 를 만드는 중이라 쓰기 충돌 피해 실행 안 함 |
| P2 | `request-ledger.py` `independent_next` / Stop 게이트 | runnable 이 전부 같은 요청(R375)일 때 «다른 열린 협업 요청 N건이 후보 밖» 경고 1줄 (원장 PARTIAL·items 0 수 집계) |
| P3 | `request-ledger.py:2249` `_CLOSE_REQ_RX` (작업 트리 보정 유지) + `ai-collab-report.py report` | 생산 쪽 검사: 보고 본문 «판정 요청» 줄이 «종결해 주세요/부분 종결해 주세요» 없이 «인정» 만 있으면 경고 · G6(줄 단위 부정 우선)은 key 별 구절 단위로 |
| P4 | `lib/claude_env.py`(게이트 아님) 또는 SessionStart | 두 계정 기억 폴더 차이 경고(이름만 비교) — 합치기는 사용자 결정 필요(계정 분리 원칙 reference_claude_account_switch) |
| P5 | `gate-isolated.py` / 손 실행 | 표적 시험 손 실행 때 게이트와 같은 TEMP 길이(`orch-gate-<tag>…`)로 돌리는 옵션 |

## 5. 계약 시험 전후

대상 = `ledger_auto_register` 를 쓰는 기존 시험 18파일 + 새 시험 1파일 (수정 전 판 = HEAD 와 같은 백업본을 잠시 되돌려 실행 · 같은 명령).

| 회차 | 결과 | 비고 |
|---|---|---|
| 수정 전 (HEAD 판) | 4 failed · 551 passed (19분 51초) | 실패 = 새 시험 3건(재현) + `test_r375_90_web_control_20261214::test_loopback_token_host_origin` 1건(수정과 무관 · 수정 뒤 통과 → 간헐 [추정]) |
| 수정 1차 | 1 failed · 554 passed | **계약 시험이 결함을 잡음**: 새 정규식 이름 `_IMPERATIVE_END_RE` 가 같은 파일 180행 기존 정규식(붙여넣기 지시 판정)과 이름이 겹쳐 덮어씀 → `test_phase19…::test_pasted_directives_registered_without_negated_approval` 실패 (붙여 넣은 번호 지시가 보고로 분류). F6(같은 이름 중복) 종류 |
| 수정 2차 (이름 `_CMD_LAST_END_RE`) | **555 passed** (5분 50초) · 새 시험 4/4 | 실기록 재분류에서 붙여넣기 종류 변화 0 확인 |

변경 = 12줄 추가(줄바꿈 형식 유지) · 커밋·push 안 함(지시 금지) — 메인이 다음 게이트 묶음에 넣을 것: `.claude/hooks/prompt/ledger_auto_register.py` + `.claude/scripts/tests/test_ledger_classify_imperative_20261223.py`.
