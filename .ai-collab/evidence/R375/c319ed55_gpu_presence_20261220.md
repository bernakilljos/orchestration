# c319ed55 GPU 후보 — 실제 장치 확인 (2026-12-20 · 이 PC)

- `nvidia-smi` 없음 (command not found) [확인]
- `Win32_VideoController`: Intel(R) Iris(R) Xe Graphics · AdapterRAM 1,073,741,824 (1GB 보고값 · 공유 메모리) · 드라이버 31.0.101.4032 [확인]
- 판단: NVIDIA GPU 없음 → nvCOMP(CUDA 전용) 대량 압축 후보는 이 PC 에서 **적용 불가** · Intel 내장 GPU 는 CUDA 미지원 [확인: 장치 목록] · 로컬 임베딩/벡터 검색 GPU 가속도 CUDA 경로 불가
- 지시 원문 «실제 GPU/VRAM/드라이버/지원 OS 확인 후 … 후보만 비교» → 확인 결과 비교 대상 없음 · 다른 PC(GPU 있는 장비)는 [미관측]
