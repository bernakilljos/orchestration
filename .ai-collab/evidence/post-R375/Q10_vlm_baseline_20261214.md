# Q10 VLM 기존 SDK 확장·화면/문서 이해 baseline
> 검증 메모 (Claude 메인 · 12-14): hook-09(.claude/hooks/hook-09-ocr-verify.sh) 는 tesseract 등 OCR 엔진 호출 없음 — PNG 를 Read 로 직접 보라는 안내 메시지만 [확인] → OCR 철회 위반 아님

**작성**: 2026-12-14 · **상태**: baseline 측정 · **검증**: [확인]/[추정]/[미확인]

---

## 1. 선행 결정: VISION-ACTION-CAPABILITY-01

### 출처 및 제약
- **문서**: `.ai-collab/post-R375-roadmap.md` 줄 14, 38
- **R375 검토**: `.ai-collab/reviews/R375.md` 줄 5

**인용 (제약)**:
> "VISION-ACTION-CAPABILITY-01 화면·문서·OCR 대안·동적 모델 선택, Local LLM OFF 유지, 16GB 기준; 철회된 OCR/Local LLM 구현 강제 금지"

**해석**: 
- Local LLM 개발 철회 · 재도입 금지 [확인]
- OCR 개발 철회 · 대안 필요 [확인]
- 동적 모델 선택 의무 [확인]
- 16GB 개인 머신 기준 [확인]

---

## 2. 기존 vision/screen/document 기능 현황 (file:line)

### 활성 기능들

| 기능 | 위치 | 목적 | 상태 | VLM 의존성 |
|---|---|---|---|---|
| **이미지 비율 검증** | `.claude/scripts/verify-image-fit.py:1-80` | 산출물 PNG 비율 → docx/pptx 페이지 비율 fit | [확인] active | None (PIL Image Read) |
| **Hook-09: OCR 검증** | `.claude/hooks/tool/hook_09_ocr_verify.py:1-23` | build/render 스크립트 감지 → hook-09 호출 | [확인] active | None (스크립트 dispatcher) |
| **RAG Multimodal** | `.claude/scripts/rag-multimodal.py` | 멀티모달 임베딩·검색 (기존 logic) | [확인] exist | [미확인] 사용 여부 |
| **Motion Render** | `.claude/scripts/render-motion.py` | claude motion 비디오 렌더링 | [확인] exist | None |
| **Render PPT/Multi** | `.claude/scripts/render-ppt-multi.py` · `render-screens.py` | 슬라이드/화면 렌더링 | [확인] exist | [미확인] screen capture tool |
| **Browser Error Capture** | `.claude/scripts/capture-browser-errors.py` | Playwright/Selenium 브라우저 에러 수집 | [확인] exist | None (에러 텍스트 only) |

### OCR 철수된 구현 (REMOVED)

| 항목 | 위치 | 상태 | 여전히 wired? |
|---|---|---|---|
| `tesseract` calls | `.claude/hooks/hook_09_ocr_verify.sh` (전문 미확인) | [추정] removed | [미확인] |
| Local LLM calls | 미발견 (현 메인에) | [확인] not present | X |
| OCR fallback logic | route.py에 명시 X | [확인] not present | X |

---

## 3. VLM 필요사항 매핑

### A. 화면 이해 (UI/screenshot 인식)

| 필요성 | 현재 상태 | 대안 | OCR 위반? |
|---|---|---|---|
| Playwright capture → 텍스트 추출 | render-screens.py 존재 | Claude vision으로 읽기 가능 (SDK native) | X |
| 에러 UI 캡처 본문 이해 | capture-browser-errors.py 존재 | text + console.error 텍스트 | X |
| 화면 레이아웃·위치 검증 | verify-image-fit.py (비율만) | Claude vision 또는 PIL detection | X |

### B. 문서 이해 (PDF/DOCX 인식)

| 필요성 | 현재 상태 | 대안 | OCR 위반? |
|---|---|---|---|
| PDF 텍스트 계층 없을 때 | hook_09 dispatcher only | pypdf 또는 pdfplumber (텍스트 계층 있을 때만) | X |
| DOCX 이미지 삽입 본문 이해 | python-docx (텍스트만) | python-docx + PIL (image read) + Claude vision | X |
| 테이블·레이아웃 추출 | 미구현 | Claude vision on screenshot | X |

### C. 동적 모델 선택

| 항목 | 현재 | 필요 | 준비도 |
|---|---|---|---|
| Gemini Flash 활성화 | CLAUDE.md § 3.2 ">500k 토큰만" | VLM 태스크별 조건 (화면 복잡도·토큰) | [추정] 설계 필요 |
| Claude vision (native) | Messages API에 `image_url` 지원 | 활용 (기존 Read tool 외) | [확인] SDK 기본 |
| Local 모델 금지 확인 | Qwen 3.8-27B 로컬 옵션 있음 | VLM은 로컬 금지 명시 | [확인] CLAUDE.md 규칙 |

---

## 4. 기존 SDK 확장 가능 경로

### 추천 구현 순서 (OCR/Local LLM 위반 없이)

#### Phase 1: 화면 텍스트 추출 (Claude vision native)
```text
Bash/Playwright capture
  → PNG 파일 생성
  → Claude Messages API (image_url 필드)
  → JSON 응답 (텍스트·좌표·에러)
```

- 위반 없음 [확인]
- 기존 render-screens.py 재사용 가능 [확인]
- 토큰 추정: 화면당 50~500 토큰 (복잡도) [추정]

#### Phase 2: 문서 이미지 본문 (Claude vision)
```text
DOCX/PDF → PIL crop (이미지만)
  → Claude vision 또는 Gemini Flash
  → 테이블·로고·차트 인식
```

- 텍스트 계층은 기존 pypdf/python-docx 그대로
- 혼합: 텍스트 계층 + vision 보조 [확인]
- 위반 없음 [확인]

#### Phase 3: 동적 모델 라우팅
```text
Task = {화면/문서, 토큰, 복잡도}
  → Claude vision < 500k → 사용
  → Claude vision ≥ 500k → Gemini Flash 검토
  → Local 금지
```

- route.py 확장 (TaskType에 `VISION` 추가) [추정]
- 기존 usage_offload.py 적용 [확인]

---

## 5. 현재 준비 상태 (by capability)

| 기능 | 존재 | 연결됨 | 테스트됨 | OCR 위반 |
|---|---|---|---|---|
| **Image Read (PIL)** | [확인] ✓ | [확인] hook-09 | [미확인] E2E | X |
| **Playwright capture** | [확인] ✓ | [확인] exist | [미확인] E2E | X |
| **Claude vision (native)** | [확인] SDK | [미확인] 미사용 | [미확인] | X |
| **Gemini Flash** | [확인] route.py | [추정] 조건식만 | [미확인] E2E | X |
| **OCR (tesseract)** | [추정] removed | [확인] X | X | [확인] 금지 |
| **Local VLM** | [확인] X | X | X | [확인] 금지 |

---

## 6. 금주 Q10 착수 조건

### 필요사항
- [ ] VISION-ACTION-CAPABILITY-01 전문 검색 (기존 논의 추가 확인)
- [ ] hook-09-ocr-verify.sh 본문 검증 (tesseract 제거 확인)
- [ ] route.py 의 Gemini Flash 활성 조건 재검토
- [ ] 16GB 기준 메모리·토큰 예산 명시

### 위험 요소
1. **OCR 우회**: DOCX 이미지 → OCR 도구 로드 금지 명시 필수
2. **Local LLM**: qwen/llama 로컬 모델 대안 아님 · Claude/Gemini만
3. **토큰 비용**: 화면당 100~500 토큰 × 동시성 → 예산 감시

---

## 요약 (6줄)

기존 SDK 확장으로 화면/문서 이해 가능. Claude vision native + Messages API (image_url) 활용, Gemini Flash는 대용량(≥500k 토큰) 조건. OCR/Local LLM 철수 완료 · 텍스트 계층 + vision 보조 혼합 모델. 동적 라우팅은 route.py 확장 · 16GB 메모리 하에서 화면당 토큰 추정·테스트 필요. 기존 render-*/verify-image-fit 파이프라인 재사용 · Phase 1 화면 텍스트 추출부터 개발 착수 가능.

---

## 참조

- `.ai-collab/post-R375-roadmap.md` (Q10 정의)
- `.ai-collab/reviews/R375.md` (VISION-ACTION-CAPABILITY-01 언급)
- `CLAUDE.md § 3.2` (AI 역할 · Gemini Flash)
- `.claude/scripts/route.py:1-150` (라우팅 정책)
- `.claude/scripts/verify-image-fit.py` (이미지 검증)
- `.claude/scripts/rag-multimodal.py` (기존 multimodal)
