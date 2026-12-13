# CONNECTIVITY-PROBE-20261212 — 원격 PC 수신 확인 (읽기 전용 진단)

> 요청: `.ai-collab/reviews/R375.md` blob 37db75a2 § CONNECTIVITY-PROBE-20261212 (커밋 6dfcc388)
> 개발 범위 아님 · 신규 R375 key 생성 없음 · 재부팅/서비스 재시작/설정 변경/프로세스 종료 0건

## 수신 확인
- [확인] 수신 PC: **대체 PC (임시 개발 PC · 기존 개발 PC 장애로 인계)** — 기존 개발 PC 와 구분
- [확인] 수신 시각: 2026-12-13 10:50 +09:00 (KST) · 요청 게시 2026-12-12 13:54 +09:00 → 약 21시간 뒤 수신
- [확인] Claude 세션: Claude Code 2.1.346 · 재부팅 후 신규 세션 (SessionStart 정상) · 권한 모드 bypassPermissions

## 진단 (이 PC 한정)
| 항목 | 결과 |
|---|---|
| 부팅 시각 / uptime | [확인] 2026-12-13 10:15:48 KST / 0.6h |
| 직전 재부팅 | [확인] 이벤트 1074(재시작 요청) 12-13 10:13 → 6006(정상 종료) 10:14 → 6005 10:16 · 비정상 종료 아님 |
| 이벤트 41 / 1001 / 6008 (최근 7일) | [확인] 0건 |
| 이벤트 2004 (리소스 고갈) | [확인] 3건 — 12-12 07:06, 08:11, 09:20 (가상 메모리 부족 경고) |
| 물리 RAM | [확인] 31.9GB 중 여유 19.2GB |
| commit 사용 / 한도 | [확인] 17.75GB / 55.94GB |
| paged / nonpaged pool | [확인] 1.02GB / 0.78GB |
| Chrome Remote Desktop (chromoting) | [확인] Running · Automatic · 최근 이벤트 Information 만 (12-12 13:48~13:51 연결/해제) · 오류 0건 |
| 네트워크 | [확인] IPv4Connectivity=Internet |
| DNS github.com | [확인] 해석 성공 |
| GitHub HTTPS | [확인] HEAD https://github.com → 200 |

## 미확인
- [미확인] 기존(장애) 개발 PC 상태 — 이 PC 에서 접근 수단 없음
- [미확인] 12-12 이벤트 2004 시점의 메모리 점유 프로세스 (이벤트 상세 미수집)

IP·계정·토큰·호스트명은 기록하지 않음.
