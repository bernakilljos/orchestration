# -*- coding: utf-8 -*-
"""R824 1068c8be t11 GPU — 읽기 전용 탐지만 (드라이버 설치·모델 내려받기·GPU 작업 실행 없음 · torch 는 import 하지 않고 설치 정보만).
호출부: detect-system.py:28 (VRAM 탐지) · classify-illustration-clip-v2.py·classify-illustration-etc-v3.py·classify-ui-categories.py (torch · 일회성 분류) ·
lookup-rule.py / rag-recall.py (chromadb·sentence-transformers · 기본 꺼짐). 게이트·훅·상태줄·git 경로에 GPU 호출부 없음."""
import importlib.metadata as md, importlib.util as iu, json, os, shutil, subprocess, sys
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
print("부하 시작:", load())
print("nvidia-smi:", shutil.which("nvidia-smi") or "없음")
if os.name == "nt":
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion,VideoProcessor | ConvertTo-Json -Compress"],
                           capture_output=True, text=True, timeout=60, creationflags=0x08000000)
        v = json.loads(r.stdout) if r.stdout.strip() else []
        for g in (v if isinstance(v, list) else [v]):
            print(f"그래픽 장치: {g.get('Name')} · AdapterRAM {int(g.get('AdapterRAM') or 0)/2**30:.1f}GiB(표기값) · 드라이버 {g.get('DriverVersion')}")
    except Exception as e:  # noqa: BLE001
        print("그래픽 장치 조회 실패:", type(e).__name__, e)
for m in ("torch", "onnxruntime", "onnxruntime-gpu", "cupy", "nvidia-nvcomp-cu12", "faiss-gpu", "chromadb", "sentence-transformers"):
    try: print(f"설치: {m} {md.version(m)}" + (" (CPU 빌드 표기)" if "+cpu" in md.version(m) else ""))
    except md.PackageNotFoundError: print(f"설치: {m} 없음")
try:
    files = [str(f) for f in (md.files("torch") or [])]
    cu = [f for f in files if "cudnn" in f.lower() or "cublas" in f.lower() or "torch_cuda" in f.lower()]
    print("torch 배포 파일 중 CUDA 라이브러리:", len(cu), "개" + (" → CPU 전용 빌드" if not cu else ""))
except Exception as e:  # noqa: BLE001
    print("torch 파일 목록 확인 불가:", type(e).__name__)
if iu.find_spec("onnxruntime"):
    try:
        import onnxruntime as ort
        print("onnxruntime 실행 제공자:", ort.get_available_providers())
    except Exception as e:  # noqa: BLE001
        print("onnxruntime 확인 실패:", type(e).__name__)
print("환경변수 CUDA_VISIBLE_DEVICES:", os.environ.get("CUDA_VISIBLE_DEVICES", "(없음)"), "· CUDA_PATH:", os.environ.get("CUDA_PATH", "(없음)"))
print("부하 끝:", load())
