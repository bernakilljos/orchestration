# R375 보완 증거 (2026-12-22 · 읽기 전용 실측 · 코드 변경 없음)

## 1. USER-STATUSLINE-PROPAGATION-20261222 (리뷰 6f1fec47 · b5812edc·e6c322c8 연결)

### 단계별 대조 (전파 대상 = `.claude/state/merge-targets.txt` 동적 발견: C:\IFRS_PJT · C:\ICMAI_PJT)
| 단계 | kit | IFRS | ICMAI | 판정 |
|---|---|---|---|---|
| 복사: statusline_context.py blob | d2a3fa7618 | d2a3fa7618 | d2a3fa7618 | [확인] 같음 |
| 복사: statusline-wrapper.sh | 7bc240d97f | 7bc240d97f | 7bc240d97f | [확인] 같음 |
| 복사: MOD token-band 5파일(plugin.json·hooks.json·register.tsx·test·types) | 기준 | 전부 같음 | 전부 같음 | [확인] 같음 |
| 설정: project settings statusLine | wrapper·padding 0·refresh 60 | 같음 | 같음 | [확인] 같음 · local override 없음(IFRS local=None · ICMAI local 파일 없음) |
| 실행: 띠 표시 파일 band-alive/band-lines | 이 세션 12:58·12:59 갱신 | 12-11 이후 없음 | **한 번도 없음** | [확인] ICMAI 에서 상태줄·띠가 이 PC 에서 실행된 기록 없음 |
| 실행: 이 PC 의 ICMAI 세션 기록 | - | - | `~/.claude/projects/C--ICMAI-PJT` 에 jsonl 0개 | [확인] 캡처(12:52)는 다른 PC 세션 [추정] |

### 차이가 생기는 경로 (코드 근거)
- statusline_context.py:3537-3553 — 띠 mod 폴더가 있어도 **이 세션 band-alive 가 120초 안에 없으면** 상태줄이 «토큰» 줄을 직접 그린다 → 같은 값이 두 렌더러(상태줄 `_bar` :2530 vs mod `bar` register.tsx:17)로 갈린다.
- 두 렌더러 반올림 차이 [확인 · 동일 입력 계산]: Python `round` = 은행가 반올림 · JS `Math.round` = 0.5 올림 → 8칸 기준 6.25·31.25·56.25·81.25% 에서 1칸 차이 (0·4·24·30·50·80·94·100% 은 같음).
  | pct | 상태줄 칸 | 띠 칸 |
  |---|---|---|
  | 4 | 0 | 0 |
  | 6.25 | 0 | 1 |
  | 24 / 30 | 2 / 2 | 2 / 2 |
  | 31.25 | 2 | 3 |
  | 94 | 8 | 8 |
- 캡처 값(24/30%·4%·94%)에서는 반올림 차이가 생기지 않는다 → 캡처의 녹색 막대 차이 원인은 반올림이 아니라 **표시 주체(띠 vs 상태줄) 차이 또는 터미널 색 처리** [추정].

### 최초 차이 단계 판정
- 복사·병합·설정 단계: 차이 없음 [확인].
- 실행 단계: 캡처한 PC 의 ICM 세션에서 띠 mod 가 로드됐는지(band-alive 생성)·Claude Code 버전·터미널은 이 PC 에서 관측 불가 → **UNKNOWN** (원인 미입증 · 지시 2항대로 수정하지 않음).
- 정적 전파 성공 ≠ 실제 렌더 확인 (merge-to-target `_statusline_check` 는 해시·설정·kit 렌더만 검사).

### 다음 실측 (그 PC 에서 · 읽기 전용)
1. `C:\ICMAI_PJT\.claude\state\band-alive-<세션>.json` 존재·갱신 시각 (없으면 띠 미로드 → 상태줄 토큰 줄 표시)
2. `claude --version` · `claude plugin list` 의 token-band 상태
3. 같은 세션 band-lines-<세션>.json 의 hw·push 값

## 2. a58567e7 잔여 — 설치 Claude 버전과 플러그인 namespace·명령 호출 결속 [확인]
| 항목 | 실측 |
|---|---|
| 설치 Claude Code | 2.1.348 |
| `claude plugin list` | 공식 마켓 4개(claude-md-management·code-review·commit-commands·superpowers) + skills-dir `token-band@skills-dir` 1개 |
| kit 플러그인 38개 | Claude 플러그인으로 **설치되지 않음** (plugins/*/plugin.json 38 · `.claude-plugin/plugin.json` name=orchestration-kit 1.0 · settings enabledPlugins 0) |
| 명령 호출 경로 | sync 결과 `.claude/commands/*.md` 189개를 `/<이름>` 로 직접 호출 (namespace 접두어 없음) · IFRS 189 · ICMAI 189 동일 |
| 명칭 전환 영향 | 명령 파일에 ORCA/ORCL/orch_names 참조 0건 → manifest name 변경이 명령 호출명을 바꾸는 경로 없음 · namespace 적용 대상은 token-band(skills-dir) 1개뿐 |

결론: 공식 문서의 `/plugin:skill` namespace 위험은 현재 설치판에서 token-band 에만 해당 · kit 명령 189개는 namespace 와 결속되지 않음.
