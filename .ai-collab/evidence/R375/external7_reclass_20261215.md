# R375 외부 차단 7건 재분류 · 7ae 자료 연결 · 713 누락 4기준 연결 (2026-12-15 · 0b65cf5d 대응)

검토 `INDEPENDENT-20261215-6af32b9d-EXTERNAL7` (커밋 0b65cf5d) 수신. 7건 모두 이번 전체 승인 보류에 동의한다. 외부 차단을 기술 PASS나 사용자 수락으로 바꾸지 않는다. 새 전체 회귀나 유료 호출은 없다. 원장 기록은 `ai-collab-report.py review-item-criterion` 기존 경로만 사용했다.

## 1. 재분류 — required ∪ 기록 기준 (원장 실측 · 이번 기록 반영 후)

직전 보고(77dee76b)의 «외부 차단만 남음 7건»은 틀렸다 [확인]. 713은 required 5개 중 4개가 원장에 **기록되지 않은(missing)** 상태였다. 7ae의 «외부 차단» 사유(유료 외부 호출 필요)는 이번 지시(ChatGPT가 실제 출력을 독립 채점)로 해소됐다.

| key | 기준별 상태 (기록만 = required 에 없는 기준) | 이번 변경 |
|---|---|---|
| 7131114a | 대상발견호환성dirty검사=pending · dryrun전파=pending · 수신ACK=external_blocked · 설정적용실행검증=external_blocked · 백업복구idempotence=pending | missing 4 → pending 3 + external_blocked 1 (근거 연결) |
| 7ae27bbd | 독립판정=pending | external_blocked → pending (채점 주체 확보 · 자료 §2) |
| b30b3fbf | PNG캡처=external_blocked | 변경 없음 |
| e48a2308 | PC별적용증거=external_blocked | 변경 없음 |
| e94a469f | 구현=verified · 표적시험=verified · 독립주체인증_기준없음호환=external_blocked | 변경 없음 |
| ed50aa60 | 독립착수증거=verified · 다중PC충돌방지=external_blocked | 변경 없음 |
| 6c231a9e | 구현=verified · 표적시험=verified · 동일크기시각변경=verified · Git출처검증=external_blocked · 동일크기시각변경_provenance(기록만)=external_blocked | 변경 없음 (§4 관계 설명) |

합계 (7건 기준 단위 18개 기준): missing 0 (이번 기록 전 4개) · pending 4 (713 세 개 · 7ae 한 개) · external_blocked 8 · verified 6. 공식 종결 75/113과 범위 보류는 분리해서 센다. 이 7건은 종결 수에 넣지 않는다.

## 2. 7ae27bbd — 독립 채점용 실제 자료 경로 (blob = HEAD 기준 git blob 앞 12자)

| 원문 요구 | 자료 | 경로 · blob | 상태 |
|---|---|---|---|
| 비식별 입력 · 사전 기대 rubric | 20사례 입력 원문·기대 rubric (case_id·review_key·priority·input_instruction·expected_rubric) | `m02-cases/cases.json` dce21d6b0e89 · `m02-cases/rubric.md` 9376e1b1044d (커밋 54ceea82) | 있음 |
| 실제 출력 · diff | 사례별 첫 제출 40자리 SHA · 대상 파일·심볼 · 함수 diff(sha256) · 그 커밋에서 추가된 시험 · 그 커밋 격리 worktree 시험 실행 · 이후 리뷰 언급 · 완료 주장 원문 | `m02-cases/judgement-mapping.json` 6978e0097a80 (8dbbecdc) · `m02-cases/diffs/M02-01..20.patch` (20개) | 있음 |
| trace (실행 기록) | 첫 제출 커밋별 격리 worktree pytest 원문 13개 (`raw/<SHA10>-<id>.txt`: 3520b9d245×6 · e76332cc63×4 · e568c009cb×3) | `m02-cases/raw/` | 있음 |
| 사례 ID ↔ 지시 원문 줄 | R375.md 지시 줄·검토 커밋·식별자·이후 후보 줄·시험 nodeid | `m02-cases/case-links.json` 035b6df49172 · `case-links-historical.json` 6047439fb94c | 있음 (후보일 뿐 판정 근거 아님) |
| 첫 통과/오판/재작업 | 독립 판정 6/20 (M02-01·05·06·18·19·20: F=0 R=0) · 14건 UNKNOWN · A 전부 UNKNOWN | `m02-cases/judgements.json` 93763cb64f39 | 부분 (구현자 판정 0건) |
| 과거 실패 유형 재현 (코드 경로) | 7개 유형 → 시험 7파일 · 342 pass · 2 skip | `failure-replay/failure-replay.md` 9867aafaf3ef · `junit.xml` 563c85d30827 · `manifest.json` aa1ec1f42edf (tested_sha 3520b9d2) | 있음 — **AI 행동 판정 아님** |
| 개선 이후 신규 최초 성공률 | 관측 1/10 · 전체 1/113~104/113 · UNKNOWN | `87855695_holdout_new_success_20261214.md` 37a0cc051b3f · `.json` b6f8d6de7ba3 | 별도 지표 |
| 검색 holdout (학습 색인) | 12문항 1위 6/12 · 색인 누락 5/12 · 정답 지정자 = Claude (독립 아님) | `8f39808f_holdout_20261215.md` 9513bed18dfa · `holdout-65/` · `holdout-66/` | 검색 품질 지표 — AI 행동 아님 |
| **학습 전후 동일 holdout AI 행동 출력 · transcript** | 없음 | — | **UNKNOWN** (자기 평가·fixture pass 로 대체하지 않음) |
| fb76 정답 fixture 7종 | 없음 (2337: 차이만 구현 · 미착수) | — | UNKNOWN |

판정 사례 사슬: `cases.json`(입력·기대) → `judgement-mapping.json`(첫 제출 SHA·diff·시험) → `diffs/M02-xx.patch` · `raw/`(실행 원문) → `case-links*.json`(원문 줄·후속 언급) → 판정자가 `judgements.json` 형식으로 F/A/R 기록. 공통 재사용: 8df4da0f·80c952b2(같은 M02 20사례) · 87855695(신규 성공률) · fb767756(fixture 없음 = UNKNOWN).

## 3. 7131114a — 누락 4기준 기존 증거 연결 (a69513a2 · aaed2723 인정 범위 재사용)

| 기준 | 소스 (merge-to-target.py) | 시험 (게이트 25deba33 pass 트리에 포함 [확인]) | 실운영 (현재 PC) | 상태 |
|---|---|---|---|---|
| 대상발견호환성dirty검사 | 등록 대상 `.claude/state/merge-targets.txt` (4곳) · `--all` 시작 커밋 고정·옛 커밋 거부·같은 커밋 건너뜀 (머리말 21~25행) · 대상 git dirty 확인 2295~2302행 · kit dirty 2323~2327행 · 판정 identical/stale-kit/target-custom (머리말 7~12행) | test_r375_df85_propagate_discovery (manifest 4종 발견) · test_r375_parallel_propagation::test_old_commit_after_new_is_refused · test_r375g_merge_force_backup::test_dirty_target_file_is_held_and_reported | 12-15 11:22 1a473e93 4대상 ok | pending (판정 요청) |
| dryrun전파 | 기본 = 미리보기 (`--apply` 없을 때) · `--all` DRY-RUN 표시 1960행 | df85::TestDryRunDiffRollback (test_dryrun_no_changes · test_dryrun_compatibility_check) · parallel::test_dry_run_summary_is_wired_and_windows_safe · r375g::test_dry_run_creates_no_backup_dirs | — | pending (판정 요청) |
| 설정적용실행검증 | `_merge_settings_file` 3153행 (hook 합집합·백업) | test_phase20_v10_safety::test_merge_to_target_only_settings_merges_with_backup | 4대상 settings 에 디스패처 등록 5곳·훅 이벤트 12종 · 대상 디스패처 직접 실행: 무해 입력 rc=0 · 창 여는 명령 rc=2 차단 (4/4 · 12-15 실측) | **external_blocked** — 다른 PC 적용·실행 실측 없음 (aaed2723 동의 범위) |
| 백업복구idempotence | 백업 `.claude/backups/kit-merge-<ts>` · 강제 원본 `kit-force-<ts>` 영구 보존 2282~2289행 · 거래 원장 되돌림 `_txn_rollback` 1643행 | test_r375_df85_txn_journal 6건 (kill 중 쓰기 → 정확 바이트 복구·외부 수정 보존) · parallel::test_restart_after_kill_resumes_idempotently · ::test_injected_network_failure_mid_target_exact_rollback · r375g 12건 | 전파 기록 72회 (ok 68 · failed 4 — 실패 대상만 되돌림) · 같은 대상 동시 실행 «건너뜀 (대상 변경 없음)» 로그 | pending (판정 요청) |

수신ACK 는 기존대로 external_blocked (다른 PC 실제 수신 · 강제 접근·기동 금지). 다른 PC 적용 증거가 없으므로 713 전체 종결을 주장하지 않는다.

## 4. 나머지 5건 — 외부 조건 · 해제 조건 · 현재 PC 증거 (1회 정리 · 반복 개발 없음)

| key | 외부 조건 | 해제 조건 | 현재 PC 증거 (재사용) |
|---|---|---|---|
| b30b3fbf | 캡처 훅 우회·해제 금지 · 실제 화면 확인 전 UX 점수 보류 | 사용자가 직접 준 화면 또는 허용된 PTY·비식별 transcript | profile 함수 표·의존성 150노드/258간선 (59차 manifest) · PNG/UX 합격 주장 없음 |
| e48a2308 | 12-04 원문 «PC 3대 각각» ↔ 11-11·11-13 사용자 단일 PC 범위 결정 충돌 | 사용자 범위 결정 또는 각 PC 기존 polling 의 실제 수신·적용·검증 기록 | 현재 PC 4대상 전파 ok·대상 디스패처 실행 (§3) · 다른 PC = UNKNOWN · 강제 기동·접속 없음 |
| e94a469f | 같은 GitHub 계정·무서명 커밋(%G?=N) → 독립 주체 식별 불가 | 검증 가능한 출처(서명·별도 계정 등) — 키·계정·서명 설정 변경은 사용자 결정 전 금지 | 구현·표적시험 verified (abed30e1·394be4da · 8b0cb3e1 시험) · 기준 없는 key 호환 반례는 인증과 별개 · 자동 적용 OFF·수동 독립 확인 유지 · SHA 만으로 인증 주장 없음 |
| ed50aa60 | 실제 다중 PC 동시 실행 증거 없음 | 사용자 범위 결정 또는 실제 다중 PC 실측 | 독립착수증거 verified · claim/lease/fencing 시험 = 현재 PC 다중 세션 모의 (다중 PC 보장과 구분) |
| 6c231a9e | Git 출처 발신 인증 (서명 키) | e94a 와 같은 인증 결정 | 구현·표적시험·동일크기시각변경 verified (4f952f60·a29b2271·37211dd4) |

6c231a9e 원장 관계: `동일크기시각변경_provenance` 는 12-06 첫 기록된 복합 기준이고, 12-07 원장 required 가 `동일크기시각변경`(verified) + `Git출처검증`(external_blocked) 둘로 나눴다. 복합 기준은 Git 출처 부분이 남아 external_blocked 로 두었다(삭제 안 함). `_criteria_gate` 는 기록된 기준 전부를 보므로 Git 출처 인증이 풀리기 전엔 이 key 가 닫히지 않는다. 그래서 인증 요구가 지워지지 않는다 [확인 · ai-collab-report.py `_criteria_gate`].

## 5. 한계

- 713 의 pending 3기준은 시험·소스·실운영 연결만 한 것이다. verified 판정은 독립 검토자에게 맡긴다 (구현자 자기 판정 X).
- 이번 묶음에서 새로 실행한 것은 4개 대상 디스패처 직접 실행(무해·차단 각 1회)뿐이다. 시험은 게이트 25deba33 의 통과 기록을 재사용했고 다시 돌리지 않았다.
- 게이트(트리 6df2a086)가 도는 중이라 문서와 원장만 별도 인덱스로 게시한다. 코드 인덱스는 건드리지 않는다.
