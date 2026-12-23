# R375 0c626a65ae75b2e9 — 대상버전ACK실행증거 · 이 PC 설치 대상 (12-23 자연 전파)

12-17 `0c626a65_closure_20261217.md` 59행: «부족한 것: 대상버전ACK실행증거 — 이 PC 의 버전·프로필 자료만 있고, ACK 기록과 다른 PC 자료가 없다».
이 문서는 **이 PC 의 설치 대상 2곳** 수신 기록만 더한다 (다른 PC = 외부 차단 그대로 · 해제 조건은 12-17 문서 4절).

자연 실행 = 12-23 10:13 kit `git merge --ff-only origin/main`(63d48c02 판정 반영) 뒤 post-merge 훅 자동 전파 (시험용 실행 아님) · 대상 쪽이 스스로 남긴 `.claude/state/kit-merge-provenance.json`:

| 대상 | 수신 시각 | 버전 | kit HEAD | 상태 | complete | mismatch · 복구 대기 · head_moved |
|---|---|---|---|---|---|---|
| IFRS_PJT | 2026-12-23T10:13:40 | 2026.12.23.005 | 63d48c0247df | no-change | True | [] · 0 · False |
| ICMAI_PJT | 2026-12-23T10:14:02 | 2026.12.23.005 | 63d48c0247df | no-change | True | [] · 0 · False |

- kit 쪽 기록 `.claude/logs/merge-to-target.log`: 두 대상 «상태줄 점검: 대상 코드 = kit 정본(해시 일치) · 커밋 63d48c02 격리 렌더» · 결과 `ok rc=0` (25.8초 · 21.4초) · kit 미커밋 23개는 «커밋된 판만 전파» 로 보류.
- kit_manifest_sha256 e7ccdd19956c… (두 대상 같은 실행 run_id 기준 manifest 1922·1916 항목 — 대상 고유 제외분 차이).
- 한계: 경량 프로필(확장 OFF) 자체의 대상 적용 실행 검증은 아님 (12-22 `0c626a65_install_profile_trace_20261222.md` 60행 «대상 적용 실행 검증 없음» 그대로) · 다른 PC ACK 없음.
