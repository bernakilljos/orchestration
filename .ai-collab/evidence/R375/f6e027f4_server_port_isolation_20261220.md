# f6e027f4 운영 서버 대 시험 격리 — 이 PC 실측 (2026-12-20 · 읽기 전용)

## 수신 대기 포트 (`Get-NetTCPConnection -State Listen` · 소유 프로세스) [확인]
- 운영성 서버: **sqlservr pid 2332 — 1433·54816** (SQL Server) · 그 밖은 OS·보안·동기화 서비스(svchost·lsass·spoolsv·OneDrive·UBIKeyService·nosstarter·I3GProc·RDP 3389)
- 앱 서버(python·node·java·IIS) 수신 대기 0개 — 운영/캡처 대상 웹 서버는 지금 이 PC 에 떠 있지 않음

## 시험 쪽 사용 [확인 · grep]
- `.claude/scripts/tests` 에서 SQL Server 접속(1433·pyodbc·mssql·SQLEXPRESS) 0건
- 고정 localhost 포트 1건: `test_approval_gate_p0.py:1266` `curl -d @… http://localhost:8080/t` — 승인 감지 **문자열 대조용**(실행 안 함)
- 서버를 띄우는 시험 3개(`test_r375_02e1_network_*`)는 OS 빈 포트 할당(port 0·bind 127.0.0.1) 사용 → 고정 포트 충돌 없음 [확인: 파일 목록 · 각 줄 미열람 = 할당 방식만 grep 근거]

## 판단
- 운영 DB(SQL Server)·운영 앱 서버와 kit 시험 사이 공유 자원 0건 [확인 · 정적+포트 실측]
- 대상 프로젝트(ICMAI·IFRS) 서버 시험은 이 kit 시험 범위 밖 — 대상 시험은 `target-test-isolated.py` 격리 사본 규칙 유지(이번 회차 실행 없음)
- 미확인: 대상 프로젝트 쪽 시험 설정(DB 연결 문자열·포트)의 격리 여부 — 대상 저장소 읽기 필요
