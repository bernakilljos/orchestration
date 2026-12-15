---
paths:
  - ".claude/scripts/statusline*"
  - ".claude/statusline.sh"
  - ".claude/rules/**"
  - ".claude/hooks/**"
  - ".claude/design-baseline/**"
---

# 운영 동결 룰 (Operational Freeze · SoT)

> **근거**: 2026-10-16 사용자 지시 — "1차 감사 → 2차 안정화 → 골든 테스트 → **FREEZE** → 실제 개발 시만 수정".
> **왜**: Claude 가 매번 "뭔가 추가" 성향 → 1년 안 hooks 500+·skills 500+ 폭주 위험. FREEZE 로 구조 안정화.

## 동결 선언

**현재 orchestration 구조를 안정화 완료 상태로 간주한다.**

## 🔒 사용자 보고 한글 검사 범위 FREEZE (2026-12-15 · 사용자 «룰이야 어떤 경우라도 동결 · 내가 지시해도 수정 못해»)

- **규칙**: 사용자 화면에 보이는 문장은 **도구 실행 직전 한 줄·진행 보고·표·최종 보고 전부** 한국어 (식별자·명령·경로·원문 오류만 원문). 못 지키면 영어로 쓰지 않는다.
- **동결 대상**: `korean_report_drift.py` 가 `_turn_assistant_texts(..., include_narration=True)` 로 도구 직전 서술까지 검사 · `standing-requirements.py` Stop 차단(STD-KOREAN-001) (원장 게이트 반복 차단 중 stop_hook_active 에서도 uuid 있는 새 영어 보고 1회 차단) · 한글 비율 기준 `LANG_MIN_HANGUL` · 시험 `test_korean_report_narration_20261214.py::test_case_e_*`.
- **금지**: 검사 대상 축소·「오탐」 이유로 서술 제외·기준 완화·시험 삭제/완화 — **사용자 지시로도 변경 불가** (해제는 이 절을 사용자가 직접 지울 때만).
- **근거**: 25cfdba3 (12-14) 이 도구 직전 서술을 「오탐」으로 검사에서 빼자 12-15 세션 중간 문장 175건 중 108건 영어 · 교정 주입 3회 (종전 세션 206건 중 0건).

## statusline FREEZE 범위 (2026-10-16 사용자 명시 재확인)

- **레이아웃** (6쌍 + 토큰·비용 단독 · 9 라인)
- **색상 체계** (ANSI color code · 강조 · 배경 · 라벨 색 · 값 색)
- **구분자** (│ · »»»»)
- **들여쓰기** (앞 공백 2칸 · col 15)
- **이모지** (🧠·🎨·💻·🧪·🧩·📊·📋·🛑·✅·🔐·🎯·📡·🚨·🤖·🔒·💰)
- **지표 소유** (한 지표 = 한 줄 · 중복 금지)
- **전파** (sync-to-team · install-to-target · merge-to-target 정책)

### 좌측 │ 세로축 정렬 FROZEN (2026-10-27 · 재확인 · 핑퐁 24+회 종결)

**최종 사용자 명시 (2026-10-27 세션 2)**: "오호 맞춰진거같아 · 동결하자... · 너무 힘들다".
**결정**: 디자인·인프라·이력·서브 포함 **11 라인 전부 FREEZE** · 다음 요청·개선 제안 모두 거절 · 재발 시 operating-principles.md § 2 범위 lock 적용.

**사용자 "이제 맞자나 · 11줄 왼쪽 | 동결 · 서브는 미검증 제외" 지시** (2026-10-27 세션 1 · commit 38f0ab3).

| 라인 | LW | pad | 상태 |
|---|---|---|---|
| 토큰 | 7 | 8 | 🔒 FROZEN |
| 디자인 | 9 | 6 | 🔒 FROZEN |
| 영향 | 7 | 8 | 🔒 FROZEN |
| 품질추세 | 11 | 4 | 🔒 FROZEN |
| 통제 | 7 | 8 | 🔒 FROZEN |
| 증명 | 7 | 8 | 🔒 FROZEN |
| 인프라 | 9 | 6 | 🔒 FROZEN |
| **서브** | **7** | **8** | ⚠ **제외 (미검증)** |
| 이력 | 7 | 8 | 🔒 FROZEN |
| DRIFT | 8 | 7 | 🔒 FROZEN |
| 비용 | 7 | 8 | 🔒 FROZEN |

**필수 전제 조건** (유지 의무):
1. VS-16 (`️` U+FE0F) 각 이모지 뒤 삽입 (신형 이모지 2cell 강제)
2. ANSI CHA (`\x1b[18G`) 좌측 `│` col 18 cursor 강제
3. padding fallback 유지 (CHA 미지원 터미널)

**조정 금지** (10 동결 라인): wcwidth 수치 일치 이론 · 자동 개선 · 리팩터링 X · 사용자 실측 우선. 서브는 사용자 재검증 지시 시 조정 가능.

**요청 줄 값 의미 재정의 (2026-11-11 §80 · 사용자 지시 "일시적으로 요청부분만 동결 풀고 하고 동결해")**: 라벨·폭·위치 불변 · 값만 `현재 R<n> <상태> · 완료 <completed>/<전체> · 승인·검증·진행·범위외·오등록·보류 · 다음 UNKNOWN` · 집계 정본 = `request-ledger.py summarize` · READY 상한 50 = 현재 요청이 Stop 을 막는 미완료일 때만 · **재동결 완료**.

**개발 줄 오른쪽 진행 표시 (2026-11-11 §87 · 사용자 지시 R237 "개발중 개발완료 이렇게 표시하자")**: 라벨·폭·위치 불변 · 개발 줄 값 끝에 현재 요청 상태만 추가 = pending·implemented `개발중`(파랑) · completed `개발완료`(초록) · verified(PARTIAL·BLOCKED)·approval_required `확인필요`(노랑) · 현재 요청 없음 = 표시 안 함 · 집계 정본 = `request-ledger.py summarize` · **재동결 완료**.

**개발 진행률·서브 1줄·줄 길이 상한 (2026-11-13 R252 · 사용자 지시 "상태줄 디자인 및 현재 작업 진행률 개선" · 실제 VS Code 캡처 판정)**: 라벨·폭·`│` 위치·11개 영역·색 체계 불변 · 개발 줄 값 **맨 앞** = `R<n> 완료단계/6(%) 마지막단계 상태` (단계 = 수정·시험·커밋·원격·전파·대상검증 · 정본 = §78 요청 추적의 성공한 도구 호출 `_req_progress` · 기록 없으면 `미계측`) · 서브 = 항상 1줄 요약 (`실행 N · 등급 · 최장 · 상세 /tasks`) · 요청 줄 «다음 UNKNOWN»·검증 줄 «build·lint·type 미구현» 제거 · 한 줄 최대 130칸 (`STATUSLINE_MAX_COLS` · Claude Code 가 COLUMNS=186 을 줘 161칸 줄이 그대로 나가던 것) · **재동결 완료**.

**개발 진행률 비율 색 (2026-11-18 R307 · 사용자 지시 "R306 2/6(33%) 이것도 %별로 색상 표시")**: 라벨·폭·위치·글자 불변 · 진행률 부분(`R<n> a/6(%)`)만 색 = 0~32 빨강 · 33~65 노랑 · 66~99 파랑 · 100 초록 · 미계측 청록 (정본 `_progress_tone` · 사용량 게이지 색과 의미 반대라 따로) · 뒤 상태 글자는 기존 `_dev_progress` 색 · **재동결 완료**.

**SoT**: `.claude/scripts/statusline_context.py` LABEL_WIDTH dict · memory `feedback_statusline_frozen_1027.md`.

- Operating Principles · Execution Contract · Request Ledger · recurrence-tracker · scope-lock 모두 정상 작동
- 2차 안정화 감사 완료 (ORCHESTRATION_AUDIT_2026-10-16.md § 다음 권장 포함)
- 골든 테스트 10개 PASS

**이후 "인터넷 뒤져서 더 보완해" 류 요청으로 hook/rule/skill/subagent 를 추가하지 않는다.**

## 추가·수정 허용 조건 (OR · 하나 이상 만족)

1. **실제 재발 문제** — recurrence-tracker 가 3회+ 승격 알림 발생
2. **검증 실패** — 골든 테스트 10개 중 하나 FAIL
3. **성능 병목** — 측정값이 임계 초과 (SessionStart >5s · prompt-dispatch >2s)
4. **공식 Claude Code 기능 변경** — Anthropic 공식 changelog 알림 ( 이상 자율 적용)
5. **크리티컬 5가지** — 시크릿·데이터손실·보안·비용·시스템손상 긴급 대응

**위 5가지 외는 "좋아 보인다"는 이유로 추가 X**.

## FREEZE 모드 운영 규칙

### 금지 (기본)

- 신규 hook 추가 (기존 수정만)
- 신규 rule 추가 (`.claude/rules/*.md`)
- 신규 skill 추가 (반복 작업 절차 외)
- 신규 subagent 추가 (기존 4개 역할 재사용 우선: investigator / implementer / reviewer / verifier)
- "WebSearch 로 더 찾아봐" 류 자율 확장

### 허용 (상시)

- 기존 룰 수정 (중복 제거·명확화)
- 발견사항 기록 (`.claude/state/audit-findings-*.md`)
- 사용자 명시 요청 (단, Change Budget NEW ≤2 · CHANGE ≤5 안)
- 외부 감사 결과 반영

## 운영 모드 전환 흐름

```text
1차 구조교정 (ORCHESTRATION_AUDIT_2026-10-16)
         ↓
2차 안정화 감사 (R13 15섹션 PASS/PARTIAL/FAIL)
         ↓
골든 테스트 10개 (T01~T10 회귀 테스트)
         ↓
안정성 90+ 확인
         ↓
FREEZE (이 룰 활성)
         ↓
실제 개발 중 재발·검증 실패·성능 병목·공식 변경 시만 수정
```

## 해제 조건

- 사용자 명시 지시 — `/unfreeze` 또는 "동결 해제" 선언
- 구조적 결함 발견 (설계 수준 재검토 필요)
- Change Budget 상한 해제가 필요한 상황 사용자 승인

**동결 해제 후** = 다시 2차 안정화 감사부터 재실행 → FREEZE 복귀.

## 관련

- `operating-principles.md` (10 원칙 · Change Budget)
- `execution-contract.md` (Request Ledger · n/n 완료)
- `docs/ORCHESTRATION_AUDIT_2026-10-16.md` (1차 감사)
- `.claude/scripts/golden-test.py` (10 회귀 테스트 — 다음 세션 작성)
- 외부 감사 § "안정화 완료 후 운영 모드로 전환"
