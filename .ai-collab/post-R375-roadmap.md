# R375 이후 독립 개발 대기열 — 2026-12-12
R375 신규 범위 추가 금지. 이 문서는 계획 및 병행 착수 지시 대기열이며 requests/R번호.md는 기존 README 승인 계약에 따라 독립적으로 발행한다. R376/R377 기존 이력 보존, 실제 번호 충돌 확인 후 배정. 사용자 실행 승인 및 보안 게이트 유지.
| 순서 | 독립 지시서 범위 | 완료 증거 |
|---|---|---|
| 1 | 병렬화·성능·Windows 안정성 | DAG 독립성, CPU/RAM/commit memory, hook/MCP/worker p50/p95/max, 3 PC 구분 |
| 2 | 토큰·동적 처리 | 동일 부하 토큰/캐시/지연/보존율, 하드코딩 제거, Spring Boot 포함 기술별 검증 |
| 3 | 전문 Agent | 원본 plugins 및 .claude/agents 실제 전수 목록, 역할·중복·누락·개별 시험 |
| 4 | Agent Common SDK | 공통 계약, 선언형 YAML, 모델/도구/DB 어댑터, 기존 소비자 호환 |
| 5 | Multi-Agent | 동적 선택·최소권한·handoff·공유 문맥·RAM/CPU admission·DAG |
| 6 | Durable Execution | 중단/재시작/lease/멱등성/체크포인트 실제 재현 |
| 7 | GEPA | GEPA-OPTIMIZATION-01 실패 분석·평가·토큰 절감·승인·롤백 |
| 8 | A-MEM/FlexA-Mem | 적응형 기억·검색·갱신·충돌·보존율·비용 실측 |
| 9 | Memory OS | working/episodic/semantic/long-term, RAG/graph 연계·격리·삭제 정책 |
| 10 | VLM | VISION-ACTION-CAPABILITY-01 화면·문서·OCR 대안·동적 모델 선택, Local LLM OFF 유지, 16GB 기준; 철회된 OCR/Local LLM 구현 강제 금지 |
| 11 | VLA | 행동 전후 검증·복구·승인·dry-run·실제 캡처 |
| 12 | Self-Healing/Self-Improving/Discovery | 기존 구현 대조, 실패→격리복구→검증→학습 효과 실측 |
| 13 | 통합 품질 | 기존 60지표 및 98점 목표, 실제 증거·전파·회귀·독립 승인 |
## 전문 Agent 확인 목록 (확정 총수 아님)
PM, 사업/서비스 기획, 아키텍트, 개발, 프론트엔드, 백엔드, DB, 디자인, UI/UX, 퍼블리셔, QA, 보안, 성능, 코드리뷰, DevOps, 문서화, 사주, 로또, 쇼핑, 교육, 자격증, 금융, 생활, 미디어, 인테리어, Physical AI. 과거 46개 추정과 57개 감사 기록은 서로 다른 집계 가능성; 원본 역할 목록 복원 후 차이표 제출. 없는 역할을 임의 확정하지 말 것.
## 기존 플러그인 로드맵 대조
docs/2026-04-19/로드맵.md 원문 전체 유지. 헤더 26개와 실제 세부 항목 수 불일치: Phase1 4, Phase2 16, Phase3 43(합계 63개 명칭, 기존 구현 중복 미제거). 실제 전수 재집계 및 원본-설치처 구분. kit은 스펙/템플릿/sync, 플랫폼은 실제 사업 로직. 수익화·MCP·디자인·성능·그로스·AI/ML·보안·인프라·데이터·교육·테스트·DB·개인·비즈니스·국제화 모두 추적.
## 운영
기존 개발/회귀 분리, 고정 SHA/격리 worktree, 미검증 배포 금지, 승인 게이트, 한국어 유지. 매시간 실제 원격 검토 및 판정, R375 종결을 일괄 선행조건으로 삼지 않고, 독립성이 확인된 후속 요청은 기존 승인 계약에 따라 병행 발행한다. 완료/부분/미개발/미검증 및 증거/의존성/담당/종결기준 기록. 계획을 구현 완료로 간주하지 말 것. 기존 R375 리뷰의 POST-R375-ROADMAP-20261212는 이 대기열을 가리키며 R375 신규 종결 항목이 아니다.

## 2026-12-12 우선순위 및 누락 보완 — 위 순서표보다 우선 적용
R375 범위 추가 금지. 아래 Q01~Q13은 독립 후속 요청 후보 ID이며 정식 R번호는 기존 승인 계약 및 충돌 확인 후 발행. 긴급도 우선, 같은 긴급도에서는 작은 독립 작업 먼저. 실제 소스 대조 후 완료된 것은 증거로 종결하고 중복 개발 금지. 규모는 추정이며 착수 전 재산정.
| 후보 | 긴급도 | 규모 | 범위 |
|---|---|---|---|
| Q01 | P0 | 소~중 | 병렬·정체·성능·Windows 안정성, 3PC 실측 |
| Q02 | P0 | 소~중 | 토큰·동적 처리·하드코딩 제거, Spring Boot 포함 |
| Q03 | P1 | 소 | 전문 Agent 원본/배포 목록 전수 대조, 누락 복원·역할 중복 제거 |
| Q04 | P1 | 중 | Agent Common SDK 및 전문 Agent 품질 개선 |
| Q05 | P1 | 중 | Multi-Agent 동적 선택·handoff·자원 admission |
| Q06 | P1 | 중 | Durable Execution·재시작·멱등성 |
| Q07 | P1 | 중 | GEPA 기존 평가 엔진 통합, 실패분석·승인·롤백 |
| Q08 | P1 | 중 | A-MEM·FlexA-Mem 기존 기억 연결·압축 비교 |
| Q09 | P1 | 중~대 | Memory OS 기존 저장·검색·생명주기 통합 |
| Q10 | P2 | 중 | VLM 기존 SDK 확장·화면/문서 이해 |
| Q11 | P2 | 중~대 | VLA 승인된 행동·전후 검증·복구 |
| Q12 | P2 | 중 | Self-Healing·Self-Improving·Discovery 기존 구현 대조 및 보완 |
| Q13 | P2 | 중 | 통합 60지표·98점 목표·검증된 공통 기능 전파 |
기존 사용자 합의: GEPA → A-MEM/FlexA-Mem → Memory OS → VLM → VLA → 공통 기능 전파 의존 순서 유지. 독립 작업은 병렬 가능. 성능72/속도70/토큰72는 과거 평가 기준이지 현재 실측값 아님. 동일 환경 전후 측정, 품질 저하 금지.
메모리 필수 계약: improvement_db.py의 기존 검색·FTS 동기화·무효화·경험 수집·ACK·백업·정리를 실제 확인하고 재사용. SQLite/FTS5/RAG 및 기존 세션/next-actions 유지. Mem0 신규 도입이나 중복 DB 신설 금지. A-MEM 관계 연결 및 FlexA-Mem 동적 압축/복원은 기존 기능과 비교하고 보존율·검색 정확도·토큰·지연·중복률 실측. GEPA는 기존 아키텍처 대체 금지, 평가/검증·승인·롤백 경계 유지. OCR/Local LLM 개발 철회 유지, VLM/VLA가 이를 우회 재도입하지 않도록 한다. 한국어 유지. 기존 증거 재사용, 불필요한 반복시험 금지. 전문 Agent 정확한 과거 46개 목록 미복원 상태를 명시하고 57개 감사 기록과 원본/배포 파일을 대조. 기존 플러그인 로드맵은 문서 표기 수와 세부 목록 불일치이므로 숫자 확정 전 실제 집계. 전체 과거 대화 복원 완료로 주장 금지.

## 2026-12-14 사용자 지시 — R375와 후속 로드맵 병행 (상충하는 종결 선행 조건보다 우선)
- R375 잔여 종결은 계속 진행하며 독립 후속 과제의 분석·설계·개발·표적시험을 일괄 대기시키지 않는다. Q03 원본/배포 Agent 목록 조사 결과를 재사용하고 Q04는 실제 agent_registry 및 호출부 대조부터 시작한다. Q01/Q02/Q06/Q07/Q10/Q12도 독립 범위 분석 가능; 기존 의존 순서와 승인 게이트 유지.
- R376/R377 명령 프롬프트 재발 검증을 Q01의 독립 표적 작업으로 즉시 진행. 기존 번호 및 이력 덮어쓰기 금지. 근거: .claude/scripts/ai-collab-report.py (_cf, _child_creationflags; blob 3d096aa30d79462c2dbb5570dcf73b1f182e9da3), .claude/scripts/tests/test_phase17_ops_fixes.py (test_r376_no_detached_process_spawn_in_hooks_and_scripts, test_r376_detached_child_opens_no_console_window; blob e86b702ba985223c02163d5e82645adfd32ca3fc), .claude/scripts/tests/test_r325_ai_collab.py (test_r377_every_subprocess_run_hides_console_from_consoleless_parent). 최신 main에서 호출부와 기존 증거 재확인 후 미충족만 수정. 콘솔 있는 부모/없는 부모, Windows 실제 창 발생 수, 정상 종료 및 사용자 의도적 터미널 보존 검증. 기존 R375 동일 항목과 중복 집계 금지.
- 고정 base SHA 및 격리 worktree, 수정 파일/공유 계약/DB 쓰기 충돌 사전 확인. 충돌 작업만 직렬화하고 독립 작업 계속. 실제 CPU/RAM/commit memory 및 작업·임시·증거 경로의 볼륨 여유와 토큰에 따라 동적 admission; 드라이브 문자·PC 경로·병렬도 하드코딩 금지.
- 후속 요청 번호는 실제 원격 이력/원장/요청 파일 충돌 확인 후 배정. R375 원장과 후속 원장·보고·증거 분리. 기존 사용자 승인·보안·외부 네트워크 시험 보류 유지. 개발과 회귀 분리, 미검증 운영 전파 금지. 회차별 실제 원격 보고 및 독립 판정, 완료/잔여/검토/승인 건수 구분. GitHub 문서 자체를 실행 승인 우회로 사용하지 않는다.
