# 부분 인정 남은 기준 3분류 (2026-12-24)

- 출처: `.ai-collab/reviews/*.md` key별 최신 판정 줄 중 approved 아닌 것 · 기준별 verdict != verified 만
- 분류 규칙(자동 · 낱말): 사용자 결정(사용자·결정·승인·비용·정책 등) / 외부 조건(외부·GPU·다른 PC·운영 관측·CI·대상 프로젝트·기간 등) / Claude 할 일(그 밖)
- key 분류: Claude 할 일이 하나라도 남으면 «Claude» · 아니면 사용자 결정 · 그 밖 외부 조건 [자동 분류 · 낱말 기반이라 오분류 가능 — 사용자 결정 표는 사람이 확인]
- 건수: {'claude': 56, 'user': 4, 'external': 5} · 합 65

| 분류 | 요청 | key | 판정 SHA | 남은 기준 (분류 · 원문 앞부분) |
|---|---|---|---|---|
| user | R375 | `4b430013e64b1ccb` | 2606c9a1 | 증분 색인 [user]   기존 부분 승인 보존; a2 목록에서 key별 offset 인덱스 미확인. pending |
| user | R375 | `52603ca445b6b8d1` | 2606c9a1 | 독립판정 [user]   기존 구현/반례 verified 보존. a6593ddf 이후 gate119 대상 작업 단위 범위⑤는 보고상 전체 gate 실패, 현재 source da0d2e0e의 사용자 결정 경계와 독립 필수 수동완료 차단 확인. pending |
| user | R375 | `a56dc4a293979aff` | 2606c9a1 | 네트워크시험 [user]   기존 로컬 4환경/격리 E2E verified 유지; 사용자 보류된 네트워크 별도. external_blocked |
| user | R375 | `ae809da97d237c7b` | 2606c9a1 | fixture 비용 [user]   기존 순서 비교·gate19 판정 보존; 신규 측정 자료 미확인. pending |
| external | R375 | `0c626a65ae75b2e9` | 2606c9a1 | 대상버전ACK실행증거 [external]   최신 문서의 자연 전파 2곳 ACK(kit HEAD 63d48c02, version 2026.12.23.005 complete true mismatch 0) 범위 인정. 설치 대상 실제 AUTO_DEV 경량 프로필 실행 전수 및 다른 PC 불충분. |
| external | R375 | `4f1cfd1e128eb2d7` | 2606c9a1 | CPU_RAM_시간분해 [external]   c3a1797c: 318 기록 중 시간124, 중앙1866s, CPU 중앙50%, commit 중앙67.25% 제출 범위 부분 인정. Defender 등장 빈도는 인과 아닌 관측. pending |
| external | R375 | `8f39808fe09f628e` | 2606c9a1 | 독립holdout_최신성_RSS토큰 [external]   7e07884d: 실제 usage 5673걸음으로 보정, 293블록의 중앙527/p90 658/max788 토큰은 추정. 기존 BM25 기준 verified 보존. pending |
| external | R375 | `996f622c7f9e0b93` | 2606c9a1 | 간접호출_버전_자식상속_원문범위매핑 [external]   205 spawn 중 관측3/정적171/unknown31; wrapper2043 중 끝66; 부모3907 중 끝64. 버전별65/98/35/7 제출 인정. pending |
| external | R375 | `fb767756261cadb9` | 2606c9a1 | 정답fixture7종 [external]   원장 정답fixture7종/ChatGPT_Claude판정대조/오합격오불합격일치율 모두 pending. 기존 judge 엔진 재사용 기준 유지. pending |
| claude | R375 | `0489578f018ecb3e` | 2606c9a1 |  |
| claude | R375 | `05d5f0dafa6b8764` | 2606c9a1 |  |
| claude | R375 | `1068c8bedb2c1393` | 2606c9a1 |  |
| claude | R375 | `1521b7a741c51805` | 2606c9a1 |  |
| claude | R375 | `168e836fb6a93466` | 2606c9a1 | 오류 학습 소비자 [claude]   실제 hook 격리 재현: failures 1, exit_code 7, /recall 패턴 검색 0. hook은 failures[], recall/learn/summarize는 patterns[] 소비. 기록 성공이 재발방지 조회로 연결되지 않음. |
| claude | R375 | `20fd33eebd8ff962` | 2606c9a1 | 기존 카운터 판정 [claude]   기존 부분 인정 유지; 새 원시 증거 식별 안 됨. pending |
| claude | R375 | `23538762ca05bf08` | 2606c9a1 |  |
| claude | R375 | `24c25790544ee86b` | 2606c9a1 |  |
| claude | R375 | `2f1a5cb7cc41323e` | 2606c9a1 |  |
| claude | R375 | `32691faf43b83b11` | a6593ddf |  |
| claude | R375 | `3490ba71a3dcfe9f` | 2606c9a1 |  |
| claude | R375 | `37432fa824ed2bbe` | 2606c9a1 |  |
| claude | R375 | `3a4322809e7441cf` | 2606c9a1 |  |
| claude | R375 | `3fec674444664908` | 2606c9a1 | 지시ID버전ACK실행검증연결 [claude]   90차 web-control /api/key 근거 사슬 표적 시험 제출 및 기존 원장 연결 기능 범위 인정. pending |
| claude | R375 | `4e032ad0424c35ff` | 2606c9a1 | 설치 환경 capability [claude]   보고의 첫 증거 runtime/훅59·58/참조 및 미리보기 쓰기0 접수. 문서 원격 조회 및 원시 재실행 독립 불충분. pending |
| claude | R375 | `4f65157a51d625f3` | 2606c9a1 |  |
| claude | R375 | `595db1d2b19a4e97` | 2606c9a1 | 설치 원자 전환 [claude]   기존 f3836083 설치 기본 stopped 및 저널 부분 판정 유지. 0c626 ACK 문서와 별도 구간임. pending |
| claude | R375 | `5b3bc151e503fb60` | 2606c9a1 |  |
| claude | R375 | `5ef23336f83b3ab8` | a6593ddf |  |
| claude | R375 | `63df9e89b157a00e` | 2606c9a1 |  |
| claude | R375 | `6527241017b723ed` | 0da9aa8e |  |
| claude | R375 | `6c231a9e41ec4e0b` | 2606c9a1 | Git출처검증 [claude]   기존 구현/표적/동일크기시각변경 verified 보존. 발신 서명 키 조건 미충족. external_blocked |
| claude | R375 | `711faa90791cc01d` | 2606c9a1 |  |
| claude | R375 | `7ae27bbd7c3e42b0` | 2606c9a1 | 독립판정 [claude]   20개 역사적 사례 독립 채점 완료. 학습 전후 동일 AI 행동 holdout 실제 transcript 미확보; 코드 회귀와 구분. pending |
| claude | R375 | `7d59cb7bc38b715b` | 2606c9a1 |  |
| claude | R375 | `7eeb42a1463cfb3c` | 2606c9a1 | 커밋 자동 연결 [claude]   a2 문서 df46ce2d decision_commit_link.py:123 및 tool-dispatch.py:93 연결 제출 접수, 기존 인정 보존. pending |
| claude | R375 | `7ef56c5b4973a852` | 2606c9a1 |  |
| claude | R375 | `80c952b24a080a72` | 2606c9a1 |  |
| claude | R375 | `873b4541b98c1a23` | 2606c9a1 |  |
| claude | R375 | `8c1425cde113b851` | a6593ddf |  |
| claude | R375 | `8df4da0f136b7be5` | 2606c9a1 | Windows정상재시작동시무결성 [claude]   격리 Windows 정본 쓰기 유실/깨짐 0, kill→재기동 20/20×3 제출. 실제 Windows/IDE 재시작 미검증. pending |
| claude | R375 | `8ff3930ce452acf0` | 2606c9a1 |  |
| claude | R375 | `9243a099682ab1c7` | 2606c9a1 |  |
| claude | R375 | `963c66a1ca9cd4cd` | 2606c9a1 |  |
| claude | R375 | `9bb9e8c3a2a4bed6` | 2606c9a1 |  |
| claude | R375 | `a3137f0ebcce1c25` | 2606c9a1 | 환경의존성원장_전수 [claude]   기존 4환경 20/20 verified; 정적 385→179 근거 기존 인정, 요청 파일 원격 조회 실패. pending |
| claude | R375 | `a4ca50f07cd98f13` | 2606c9a1 |  |
| claude | R375 | `a60ef0ea20090044` | a6593ddf |  |
| claude | R375 | `a9a4cd89c1eaf22c` | 2606c9a1 | 예측 실적 일치 [claude]   기존 worker cap 부분 인정 및 df46ce2d 보고에 예측-실적 오차 기록 없음. pending |
| claude | R375 | `aaa60d14ec2375db` | 2606c9a1 |  |
| claude | R375 | `b522fc181f818b59` | 2606c9a1 |  |
| claude | R375 | `bcb8413c0a48b0ca` | 2606c9a1 |  |
| claude | R375 | `bde0fe4ea4972d71` | 2606c9a1 |  |
| claude | R375 | `ce4fcf092c7f898a` | 2606c9a1 | 동적병렬도_admission [claude]   기존 db3a2099 미확인 프로세스 보수 판정만 인정. 보고 gate113 CPU 예산 이중 차감 및 재시험 작업트리 복귀 결함 존재. pending |
| claude | R375 | `ce9fa9bd925b14a0` | a6593ddf |  |
| claude | R375 | `d09a97564bf21ec3` | 2606c9a1 | 환경 최신행 기준 [claude]   df46ce2d promote-experience 192~205 최신 성공행 연결 보고 접수; 기존 부분 보존. pending |
| claude | R375 | `d2ef5931491a0245` | 2606c9a1 | 워커 비교 유효 표본 [claude]   기존 부분 인정 보존; 실패6 및 동시부하 4worker433s는 비교에서 제외. pending |
| claude | R375 | `d65df684fc4ad2fd` | 2606c9a1 |  |
| claude | R375 | `d9a7f80d990029cc` | 2606c9a1 | 증분 재사용 경계 [claude]   기존 d2a3fa76·ea854f23 및 8 pass 인정 보존. pending |
| claude | R375 | `d9c3c29a8dec3746` | 2606c9a1 |  |
| claude | R375 | `dec173d39ad09de4` | 2606c9a1 |  |
| claude | R375 | `e6c322c89ac698ed` | 2606c9a1 |  |
| claude | R375 | `e818ff066bf284ec` | 2606c9a1 |  |
| claude | R375 | `e94a469fed49cb54` | 2606c9a1 | 독립주체인증_기준없음호환 [claude]   ai-collab-report.py da0d2e0e:1920 독립 필수 수동 완료 거부 확인, 기존 abed30e1/394be4da verified 보존. external_blocked |
| claude | R375 | `eef8804a22b54591` | 2606c9a1 |  |
| claude | R375 | `f482275da916c505` | 2606c9a1 | 시간 비교 측정 [claude]   기존 부분 판정 및 로그 보존; 신규 동일조건 ABBA 원시 자료 미확인. pending |

## 사람 재판정 (자동 «사용자·외부» 9건 · Claude 가 원문 대조)

| key | 자동 | 재판정 | 근거 (판정 원문) |
|---|---|---|---|
| `a56dc4a293979aff` | user | **사용자 결정** | «사용자 보류된 네트워크 별도 · external_blocked» — 네트워크 시험 범위를 사용자가 보류 → 유형 8(범위 종결) 또는 6(보류) 결정 필요 |
| `52603ca445b6b8d1` | user | Claude 할 일 | 남은 것 = gate119 대상 작업 단위 범위⑤ 전체 gate 실패 확인 · «사용자 결정 경계» 는 구현 대상 낱말 |
| `4b430013e64b1ccb` | user | Claude 할 일 | «부분 승인 보존» 의 승인 낱말 오분류 · 남은 것 = key별 offset 인덱스 확인 |
| `ae809da97d237c7b` | user | Claude 할 일 | 남은 것 = fixture 비용 신규 측정 자료 |
| `0c626a65ae75b2e9` | external | **외부 조건** | «설치 대상 실제 AUTO_DEV 경량 프로필 실행 전수 및 다른 PC 불충분» — 다른 PC 실측 필요 |
| `4f1cfd1e128eb2d7` | external | Claude 할 일 | 남은 것 = CPU·RAM 시간 분해 추가 근거 (이 PC 기록으로 가능) |
| `8f39808fe09f628e` | external | Claude 할 일 | 남은 것 = 토큰 추정치를 실측으로 (이 PC 기록) |
| `996f622c7f9e0b93` | external | Claude 할 일 | 남은 것 = unknown 31 spawn 원문 범위 매핑 |
| `fb767756261cadb9` | external | Claude 할 일 | 정답 fixture 7종·판정 대조 미작성 |

**재판정 결과**: 부분 인정 65건 = Claude 할 일 63 · 사용자 결정 1 (`a56dc4a2` 네트워크 시험 범위) · 외부 조건 1 (`0c626a65` 다른 PC 실측)
