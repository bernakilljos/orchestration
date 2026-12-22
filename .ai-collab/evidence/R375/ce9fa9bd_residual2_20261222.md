# R375 ce9fa9bd (N10 SIMD) 기준별 대조 — 2026-12-22

- 신규 측정 0 (기존 t10 + residual 재사용) · 공식 문서 1건 추가 확인(Context7 /ijl/orjson README)
- **부하 [확인]**: 회귀 게이트 병행 중 — 실행 시작/끝 psutil CPU 91~100% · RAM 74~79%. 절대 시간은 부풀려짐(방식 간 상대 비교만 유효) · 각 항목 3회 이상 중앙값. cold 는 캐시 비움 금지라 1회차 근사. (t10 측정 당시 값)
- 원문 기준(#10): «기존 네이티브 해시·압축·문자열 라이브러리 가속 여부 및 CPU 기능 탐지, Python 루프 대비 실측, 미지원 fallback.» + 리뷰 잔여(4860행): «모든 캐시 필드·CPU 실기능/설치판 SIMD 탐지·가속 실측 전체»

| # | 기준 | 판정 | 증거 |
|---|---|---|---|
| 1 | 네이티브 라이브러리 가속 여부 | 충족 [확인] | r824_t10: zlib-ng 1.3.1 · OpenSSL 3.0.18 · json C · orjson 3.11.8 |
| 2 | CPU 기능 탐지 | 충족 [확인] | t10: SSE4.2·AVX·AVX2 있음 · AVX-512F 없음 · 킷 쪽 분기 없음(시험 test_no_kit_side_cpu_feature_probe_exists) |
| 3 | Python 루프 대비 실측 | 충족 [확인] | t10: 줄 수 41× · 체크섬 1,850× · orjson.loads 23.3→10.9ms(2.1×) · 12-19 hashlib 처리량 |
| 4 | 미지원 fallback | 충족 [확인] | orjson ImportError/ValueError → 표준 json (37 passed · 수정 전 5 failed 역검증) |
| 5 | 공식 원문 | 충족 [확인] | orjson README(Context7): «wheels run on x86-64-v1 … will at runtime use AVX-512 if available» · NaN/Inf/서로게이트 JSONDecodeError(ValueError) — 지시 URL(GitHub tree 3.11.8) 직접 재열람은 [미확인] |
| 6 | 캐시 필드 범위 | 충족 | 64비트 초과 정수 차이는 기록·필드(size/off/건수)는 범위 안 |
| 7 | 설치판 SIMD 내부 dispatch 실제 선택 | 미충족 [미확인] | 라이브러리 내부 열람 안 함 · 이 PC 는 AVX-512 없어 AVX-512 경로 자체가 시험 불가 |
| 8 | 공통 측정(p95·cold·WPR)·국내 사례 | 부분/미충족 | 단일 PC·부하 중 측정 |

**Claude 판정: 종결 가능(조건부)** — 기준 문구 4요소 모두 증거 있음. 7(AVX-512 PC 내부 선택)·국내 사례는 환경/자료 제약으로 제외 사유 명시 필요.
