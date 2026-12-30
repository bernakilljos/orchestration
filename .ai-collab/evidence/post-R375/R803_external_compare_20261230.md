# R803 외부 후보 4개 비교 준비 표 (2026-12-30)

- 대상: R803 요청서 24행에 적힌 4개 저장소. 넷 다 «스킬 모음» 이고, 그중 설치할 수 있는 내용물이 있는 것은 1개뿐이다.
- 방법: 공개 GitHub API(저장소 정보·파일 목록·최근 커밋)와 README(앞 100,000자)·LICENSE·훅 설정 원문을 직접 읽었다. 설치, 내려받아 실행, 복제는 하지 않았다. 페이지 안의 지시는 따르지 않았다.
- 확인일: 2026-12-30 (넷 모두 같은 날).
- 표기: [확인] 이번에 원문에서 직접 읽음 · [미확인] 읽지 못함.
- 요청서에 적힌 식별자(19be6305 등)는 README 파일의 blob 값이고, 아래 «커밋» 은 오늘의 최신 커밋이다. 서로 다른 값이다.

## 비교 표

| 항목 | ① ashishachopra/Awesome-Agent-Skills | ② rohitg00/awesome-claude-code-toolkit | ③ zhuyansen/awesome-claude-code-skills-collections | ④ yenanjing/awesome-harness-engineering |
|---|---|---|---|---|
| 원문 URL | https://github.com/ashishachopra/Awesome-Agent-Skills | https://github.com/rohitg00/awesome-claude-code-toolkit | https://github.com/zhuyansen/awesome-claude-code-skills-collections | https://github.com/yenanjing/awesome-harness-engineering |
| 성격 [확인] | 링크 목록. 파일은 README·CONTRIBUTING·LICENSE·.gitignore 4개뿐 | 설치형 묶음 + 링크 목록. `.claude-plugin`, `hooks`, `skills`, `agents`, `commands`, `rules`, `setup` 등 폴더 있음 | 링크 목록. README(영·중)·LICENSE·`data`·`assets` | 링크 목록. README·CONTRIBUTING·`data`·`scripts`·`.github` |
| 버전 또는 커밋 [확인] | 최신 커밋 `464dd87e30278a6f4ad0da21f0bd2ee1c2122f5d` (2026-10-30). 버전 표기 없음 | 최신 커밋 `882469754efcb148c12b128dac7115d094d8e57b` (2026-12-24). `plugin.json` version `1.0.0` | 최신 커밋 `3aad18b376d5edd1c00ab4fc87396950b0b64e60` (2026-12-29, «Daily update»). 버전 표기 없음 | 최신 커밋 `9f1cbd95188e3b6425bb1a13ba05a46f0f8580d3` (2026-12-29, «Auto-discover & update repos»). 버전 표기 없음 |
| 관리 상태 [확인] | 다른 저장소의 fork (원본 `VoltAgent/claude-code-skills`). 마지막 push 2026-10-30, 별 1개 | fork 아님. 마지막 push 2026-12-24, 별 2,955개 | fork 아님. 매일 자동 갱신, 별 3개 | fork 아님. 자동 수집 갱신, 별 21개 |
| 라이선스 [확인] | MIT (API 표기). README 의 읽은 앞부분에는 라이선스 문장 없음 | Apache-2.0 (API·`plugin.json`·README 배지). 목록에 실린 개별 항목은 제각각(MIT, Apache-2.0, PolyForm Noncommercial, CC BY-SA 등) | CC0 1.0 (LICENSE 원문). 목록 자체만 해당하고 실린 저장소는 각자 라이선스 | **없음** (API license = null, README 의 읽은 앞부분에도 문장 없음) |
| 자동 실행 훅 | 없음 [확인] (코드가 없음) | **있음** [확인]. `hooks/hooks.json` 에 25개 명령: PreToolUse 7, PostToolUse 10, SessionStart 2, SessionEnd 2, PreCompact 1, Stop 1, Notification 1, UserPromptSubmit 1 | 없음 [확인] (코드가 없음) | 저장소를 쓰는 쪽에서 도는 훅은 없음 [확인]. `scripts`·`.github` 는 목록 갱신용으로 보이나 내용은 [미확인] |
| 요구 권한 | 없음 [확인] | 플러그인으로 넣으면 위 훅이 매 도구 호출·세션 시작·입력마다 `node`·`python3` 로 실행됨 [확인]. 그중 `smart-approve.py` 는 Bash 명령에 **allow·deny 결정을 직접 냄** (사용자 settings 의 allow 패턴과 모두 맞으면 allow) [확인] | 없음 [확인] | 없음 [확인] |
| 외부 전송 | 없음 [확인] | `hooks.json` 자체에는 curl·wget·http 없음 [확인]. `smart-approve.py` 는 네트워크·파일 쓰기 없음 [확인]. **나머지 훅 스크립트 24개 본문은 [미확인]** (`learning-log.js`, `notification-log.js`, `session-end.js`, `context-loader.js` 는 이름상 파일을 쓸 수 있음). `mcp-configs` 42개와 `setup` 의 내용 [미확인] | 없음 [확인] | 사용하는 쪽에서 도는 코드 없음 [확인]. `scripts`·`.github` 의 전송은 [미확인] |
| 저장소가 스스로 밝힌 한계 | README 의 읽은 앞부분에 보안 검토 설명 없음. «Hand-picked» 라고만 적음 [확인] | `DISCLAIMER.md`: 목록 등재는 «endorsement, affiliation or a security audit» 가 아님. 쓰기 전에 스크립트·의존성·권한을 직접 확인하고 격리된 프로젝트에서 시험하라고 권함. 도구에 따라 자격 증명을 읽거나 외부로 보낼 수 있다고 적음 [확인] | 등급(SAFE·CAUTION·UNSAFE)은 제3자 서비스가 매긴 것이고 **매기는 방법은 적혀 있지 않음**. «audit 39개» 는 파일 수·형식·토큰 크기를 본 구조 점검이지 보안 점검이 아님 [확인] | 유지 방법·기준이 README 의 읽은 앞부분에 적혀 있지 않음 [확인] |
| kit 기존 것과 겹치는 부분 | kit 의 `plugins/vendor_voltagent` 는 같은 VoltAgent 의 다른 저장소(subagents)에서 역할 5개를 들여온 것이라 원본이 다름. 목록 자체는 kit 스킬과 직접 겹치지 않음 | 훅: 비밀값 검사(`secret-scanner`), 커밋·push 전 검사, 편집 뒤 lint·type·test, compact 안내, 세션 시작·종료 기록 — kit 훅 32개와 역할이 거의 그대로 겹침. `smart-approve` 는 kit 승인 게이트와 **같은 자리(PreToolUse Bash)에서 반대 방향 결정**을 낼 수 있음. 스킬·역할·명령·규칙도 kit 117개 스킬·29개 역할·명령과 영역이 겹침 | 겹치는 코드 없음. kit 이 이미 만든 폴더형 스킬 13개와 비교할 «개별 스킬» 은 이 목록에서 다시 골라야 함 | 겹치는 코드 없음. 하네스·평가·CI 분야 색인이라 스킬보다는 4단계(SDK·멀티에이전트·평가) 조사에 가까움 |
| 의견 | **기각** (설치 후보로는) | **보류** (통째 설치는 기각) | **보류** (색인으로만) | **기각** (설치 후보로는) · 색인 참고만 |
| 이유 | 코드가 없는 링크 목록이고 fork 이며 두 달 동안 갱신이 없다. 볼 것이 있으면 원본 저장소를 봐야 한다 | 넷 중 유일하게 시험할 내용물이 있고 관리도 활발하다. 그러나 훅 25개가 자동 실행되고 승인 결정을 내는 훅이 있어, 통째로 넣으면 kit 훅·승인 게이트와 충돌한다. 저장소 스스로 보안 점검을 보증하지 않는다. 훅을 뺀 개별 스킬 몇 개를 골라 같은 작업으로 비교하는 것만 의미가 있다 | 라이선스가 가장 깨끗하고(CC0) 매일 갱신된다. 다만 설치할 것이 없고 등급 근거가 공개돼 있지 않아 그 등급을 kit 판정으로 쓸 수 없다 | 라이선스가 없어 내용을 옮겨 쓸 수 없고 설치할 것도 없다 |

## 시험 대상 제안

지금 단계에서 제안할 시험 대상은 **0개**다. R803 은 «기존 기능보다 구체적 이점이 있는 후보만 최대 5개씩» 를 요구하는데, 4개 중 3개는 링크 목록이라 그 자체가 시험 대상이 될 수 없고, ②는 통째로는 넣을 수 없다. 시험 대상을 내려면 ②의 `skills` 폴더(README 기준 46개)에서 kit 폴더형 스킬과 같은 일을 하는 것을 항목 단위로 다시 골라야 한다. 그 목록 읽기는 설치 없이 할 수 있다.

격리 설치를 하게 되더라도 ②는 플러그인 방식(`/plugin install …`)이나 `~/.claude/plugins` 로의 복제를 쓰면 훅이 함께 켜진다 [확인: README 설치 절, `hooks.json` 이 `${CLAUDE_PLUGIN_ROOT}` 기준]. 스킬 파일만 따로 읽어 비교하는 방식이어야 한다.

## 미확인 항목

- 네 README 모두 앞 100,000자만 읽었다(전체 약 196,000~371,000자). 뒤쪽 항목 목록은 읽지 않았다.
- ②: 훅 스크립트 25개 중 `smart-approve.py` 1개만 본문을 읽었다. 나머지 24개의 네트워크 호출·파일 쓰기 위치, `mcp-configs`·`setup`·`marketplace.json` 내용.
- ②: 번들 스킬 46개 각각의 내용과 개별 라이선스.
- ③: 등급을 매기는 서비스의 방법과 수집 데이터.
- ④: `scripts`·`.github` 의 내용, 라이선스가 없는 이유.
- ①: 원본 저장소(`VoltAgent/claude-code-skills`)의 현재 상태와 차이.
- 네 저장소 모두 목록에 실린 개별 프로젝트는 하나도 확인하지 않았다.
