# TW-1·TW-2 — Digital Twin 2D 패널 캡처 ↔ 시안 대조 (2026-12-23)

연결: R375 key 3fec674444664908 · b30b3fbf21ed8d0e · e48a23081b4c6394 (계획표 `post-R375/Q01_Q13_reclass_20261223.md` 단위 7)

- 캡처: `.ai-collab/evidence/R375/tw_panel_20261223.png` (1280 폭 전체 페이지)
- 캡처 방법: 기존 `d65df684_screen_capture_20261218.py` 그대로 재사용 — `web-control.py serve` 를 창 없이(CREATE_NO_WINDOW) 기동 → 헤드리스 Chromium 이 loopback(127.0.0.1·토큰) 페이지만 열어 PNG → 서버 종료·`web-control.json` 복원. 보이는 창·다른 창 캡처 0.
- 시안: `.ai-collab/design/digital-twin-reference.svg` (토폴로지) · `.ai-collab/design/web-control-reference.svg` (관제 골격)
- 데이터: 이 PC 실제 원장 (재캡처 · 한국어 상태 수정 후) — 화면 값은 기록에서 읽은 것만 [확인]

## 1. digital-twin-reference.svg ↔ 캡처

| # | 시안 항목 | 캡처 (실제 화면) | 판정 | 비고 |
|---|---|---|---|---|
| 1 | 상단 ChatGPT 노드 → Orchestration | 상단 «ChatGPT 협업 · 새 지시» → «지시·보고» 간선 | O | 상태 = 협업 원장 ack 비교 |
| 2 | 좌측 개발 PC | «이 PC · 노트북» (GetSystemPowerStatus 배터리 있음) | O [확인·API 값] | 실제 섀시 판별은 배터리 증거만 · 사용자 설정 `ORCH_DEVICE_TYPE` 우선 |
| 3 | 좌측 노트북 (두 번째 장치) | «다른 PC · UNKNOWN» 점선 테두리 · «미수신 ?» 점선 간선 | O (시안과 다르게 정직 표기) | 다른 PC 상태 기록 경로 없음 → 고정 이름·수 하드코딩 X |
| 4 | 중앙 Orchestration | «Orchestration 세션 · 진행 중» (원장 status pending 을 기존 KO 표로 한국어 표시) | O | 노드 클릭 → 하단 상세 |
| 5 | 우측 Agent pool | «Agent pool · 실행 5개» → 흐름 간선 (실행 중) | O | active-agents.json |
| 6 | GitHub · 원장 DB (1 노드) | «GitHub · kit 2cd7138f» + «원장 · 열린 요청 340건» 두 노드로 분리 | 변경 | 원천이 다름 (git vs 원장 파일) — 분리해야 UNKNOWN 을 따로 표시 가능 |
| 7 | 하단 전파 대상 | «전파 대상 · 0/4 현재 HEAD» ← «kit 복사» | O | merge-to-target 기록만 (대상 실행 검증 아님) |
| 8 | 시안에 없음 | «회귀 게이트 · 진행 중» 노드 + «회귀» 흐름 간선 | 추가 | 계획표 TW 행 «게이트» 노드 지시 |
| 9 | 흐름 점선 애니메이션 (전 간선) | 최근 10분 실제 이벤트 간선만 흐름 (실행·하위 Agent·회귀·기록) · 커밋·kit 복사 = 정지선 | O (조건 강화) | 로드맵 «실제 이벤트에만 흐름» · reduced-motion 시 정지 |
| 10 | 2D / 3D / 토폴로지 전환 | 2D 만 | X (후순위) | 계획표 «3D 는 선택형 — 후순위» |
| 11 | 하단 문구 «자원·진행률·협업·이벤트 … 공통 데이터 모델» | 같은 페이지 아래 기존 카드 그대로 · 같은 `/api/state` 응답의 `topology` 필드 | O | 별도 대시보드·새 상주 프로세스 X |

## 2. web-control-reference.svg ↔ 캡처 (기존 관제 골격 유지 확인)

| 시안 구역 | 캡처 | 판정 |
|---|---|---|
| 8단계 흐름 (요청→완료) | 상단 8카드 그대로 | O |
| 진행률 · Agent·회귀 · 시스템 자원 3카드 | 그대로 (Twin 패널은 흐름과 3카드 사이 삽입) | O |
| 협업 지시·독립 검토 / 전파 대상·실제 적용 | 그대로 | O |
| 최근 이벤트 · 다음 작업 · 완료 시에만 닫기 | 그대로 | O |

## 3. 남은 차이·미확인

- [미확인] 시안의 원본 PNG(«57993») 는 경로를 받지 못해 SVG 시안으로만 대조.
- 간선 라벨 «하위 Agent» 가 선과 일부 겹침 (가독성 경미) — 기능 영향 없음.
- 3D 전환·상세 클릭의 별도 팝업은 미구현 (상세는 패널 하단 한 줄).
- CPU/RAM/GPU 비용 측정은 이번 범위 밖 (패널 계산 = 이미 읽은 snapshot 재사용 + 전원 API 1회 + git 1회).

## 4. 3D 보기 추가 (2026-12-31 · 표 10번 «후순위» 해소)

- 캡처: `.ai-collab/evidence/R375/tw_panel_3d_20261231.png` (이 PC 실제 원장 · 같은 `/api/state` 의 `topology`)
- 2D/3D 전환과 선택 기억. 기본은 3D 로 바꿈: 12-14 확정문은 «저부하 2D 기본» 이나, 12-23·12-31 사용자가 2D 그림이 아닌 디지털 트윈을 요구함.
- [미확인] 사용자가 말한 ChatGPT 이미지 원본은 여전히 받지 못함. 이번 3D 는 SVG 시안의 배치를 따른 것이며 그 이미지와 대조한 것이 아님.
- 비용 (12-31 · 헤드리스 Chromium · 1600폭 · 6초씩 2회): 브라우저 메인 스레드 3D 12.2·12.9%, 2D 9.0·9.3% · 스크립트 메모리 2~4MB. GPU·실제 브라우저 창은 [미측정].
