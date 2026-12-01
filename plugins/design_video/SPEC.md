# design_video — 실구현 명세·현재 상태 (SPEC)

> 2026-12-01 R375 개선 10: 커맨드 8개 본문이 `../SPEC.md` 를 가리키는데 파일이 없었다(끊긴 참조). 이 문서가 그 자리다.
> 근거: 2026-12-01 읽기 전용 조사(R375 52차 보고 «디자인·미디어» 절) — 실제 코드·설치 상태 기준. 추측은 [추정] 표기.

## 1. 현재 상태 (사실)

| 영역 | 상태 | 근거 |
|---|---|---|
| 커맨드 8개 (`video-edit`·`video-shorts`·`video-subtitle`·`video-template`·`video-thumbnail`·`video-restore`·`image-restore`·`audio-restore`) | **명세만(spec-only)** — 입력 검증·드라이런 틀까지, 실제 렌더 호출 없음 | `commands/*.md` |
| 영상 출력 MP4·GIF·WebM | 생성 코드 없음 | 저장소 전체 검색 0건 |
| FFmpeg | 설치 확인만(`scripts/check-ffmpeg.sh`) · 렌더 호출 0건 | 이 PC: ffmpeg 8.1 full_build |
| Remotion | 문서만(`skills/skill-video-remotion.md`) · 미설치 | `npx --no-install remotion` 실패 |
| `video-restore` 도구 | `setup/modules/10-video-restore.bat` 가 `tools/video-restore.py` 를 복사하도록 돼 있으나 저장소에 `tools/` 없음 | UNKNOWN |
| 정적 그래픽 경로 (참고 · 다른 플러그인) | 동작함 — HTML/CSS → Playwright PNG(`.claude/scripts/render-ppt-multi.py`) → python-pptx · 검증기 6종 | `design_ppt` |

README 의 `Status: stable` 은 커맨드 구성(이름·인자 틀) 기준이며 **영상 렌더 기능 기준으로는 미구현**이다.

## 2. 구현 계약 (다음 단계 · 기존 자산 우선)

1. **렌더 엔진 선택은 실제 가용성 기준** — 이미 있는 Playwright(HTML 애니메이션 캡처) + FFmpeg(인코딩)을 우선. Remotion·GSAP·three.js·Lottie 는 후보일 뿐 필수 설치 아님. 없는 엔진 = UNKNOWN 또는 안전 대체(정적 PNG).
2. **입력 → 출력 흐름**: 목적(자연어) → 스토리보드(JSON: 장면·객체·타임라인·키프레임·이징·전환·데이터 바인딩) → 장면 HTML → 프레임 캡처 → 인코딩 → 검증.
3. **설정화** (하드코딩 금지): 해상도·FPS·길이·비율·폰트·브랜드 색·데이터 소스. 접근성: `prefers-reduced-motion` 존중(디자인 토큰 `plugins/design_system/tokens/all.css` 재사용).
4. **검증** (기존 검증기 재사용): ffprobe 로 길이·FPS·프레임 수 · 추출 프레임에 `verify-ppt-overflow.py`(잘림)·`verify-render-coverage.py`(빈 영역)·`design-gate.py image_diff_ratio`(기준 프레임 비교) · 한글 글꼴 적용·텍스트 잘림·대비 확인. 코드 생성만으로 «영상 완성» 보고 금지.
5. **자원**: 작업 전체 timeout · 브라우저·FFmpeg 자식 트리 회수(merge-to-target `_run_tree` 계약과 같은 방식) · 16GB 단일 PC 순차 실행 · 상주 서비스 금지.
6. **비밀·외부**: 외부 업로드 자동화 금지 · 외부 데이터·비밀 미포함.

## 3. 승인·확인이 필요한 것

- Remotion: 일정 규모 이상 회사는 유료 라이선스 — 도입 전 사용자 결정.
- GSAP: 라이선스 문구 확인 후 도입.
- FFmpeg full_build 는 GPL 구성 — kit 에 동봉해 재배포하지 않음(사용자 PC 설치 사용 유지).
- 새 패키지 설치(moviepy·ffmpeg-python 등)는 필요할 때만, 사용자 범위 안에서.

## 4. 16개 모션 효과 매핑 (2026-12-01 조사)

기존 0 · 부분 2(라인 드로잉 = 정적 SVG dasharray · 알림 팝업 = Toast 템플릿, 모션 없음) · 미구현 14
(파티클 글자·블롭 모핑·카드 3D 플립·그리드 웨이브·키네틱 타이포그래피·지구본 연결·카드 셔플·숫자 카운트업·리본 트위스트·로고 리빌·행성 궤도·지도 경로·결제 상태 전환·체크/컨페티).
고정 16개 템플릿이 아니라 위 2의 장면 계약 조합으로 만든다.
