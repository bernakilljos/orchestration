"""R375 c319ed55 — GPU 장비(로컬 NVIDIA) 에서 kit 로컬 임베딩·벡터 검색 후보의 CPU vs GPU end-to-end 측정.

기준 원문(review_items_seen c319ed558553fa3c): 실제 GPU/VRAM/드라이버 확인 후 nvCOMP 대량 압축·기존 로컬 임베딩/벡터 검색 후보만 비교 ·
초기화/전송/VRAM/CPU 경쟁 포함 end-to-end 측정 · 일반 pytest/Git/Hook/작은 JSON GPU 강제 금지 · GPU 미지원 시 CPU 유지.

측정 대상 = kit 이 실제로 쓰는 것만:
  - 임베딩 모델: lookup-rule.py _EMB_MODEL 기본값 (paraphrase-multilingual-MiniLM-L12-v2 · local_files_only)
  - 말뭉치: lookup-rule 색인 대상과 같은 종류 (.claude/rules/*.md · CLAUDE.md · guide.txt) 를 문단 단위로 나눔
  - 벡터 검색: 정규화 임베딩 내적 top-k (lookup-rule 의 코사인 검색과 같은 계산)

end-to-end 구성:
  cold  = 새 프로세스: import torch + 모델 로드 + 장치로 이동(GPU 면 CUDA 컨텍스트 생성 포함) + 전체 말뭉치 임베딩 + 질의 검색
  warm  = 같은 프로세스에서 모델 로드 뒤: 임베딩만 / 검색만(GPU 는 호스트→장치 전송 + 결과 회수 포함)
  각 1회 워밍업 제외 · 반복 N 회 중앙값·p95 · 결과 일치(CPU vs GPU 임베딩 코사인 · top-k 색인 동일) 대조
  자원: 프로세스 CPU 시간(경쟁) · GPU 최대 할당 VRAM · nvidia-smi 사용률·메모리 시작/끝

실행: python -X utf8 .ai-collab/evidence/R375/c319ed55_gpupc_embed_vector_bench_20261222.py [--runs 5] [--json out.json]
생산 코드 수정 없음 · 외부 호출 없음(모델은 로컬 캐시만).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODEL = os.environ.get("LOOKUP_EMB_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
QUERIES = ["검증 후 보고", "위험 명령 승인", "대상 확정 우선", "전파 강제 교체", "회귀 게이트 트리 고정",
           "한글 인코딩 깨짐", "창 띄우지 않기", "완전본 원칙", "고집 금지", "메모리 80% 병렬 축소"]


def corpus() -> list[str]:
    files = sorted((ROOT / ".claude" / "rules").glob("*.md")) + [ROOT / "CLAUDE.md", ROOT / "guide.txt"]
    out: list[str] = []
    for f in files:
        try:
            t = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for para in t.split("\n\n"):
            p = para.strip()
            if len(p) >= 40:
                out.append(p[:2000])
    return out


def smi() -> dict:
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20)
        u, m = [x.strip() for x in r.stdout.strip().split(",")[:2]]
        return {"gpu_util_pct": int(u), "gpu_mem_used_mib": int(m)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


def stats(xs: list[float]) -> dict:
    xs = sorted(xs)
    p95 = xs[min(len(xs) - 1, max(0, int(round(0.95 * (len(xs) - 1)))))]
    return {"median_s": round(statistics.median(xs), 4), "p95_s": round(p95, 4), "n": len(xs),
            "min_s": round(xs[0], 4), "max_s": round(xs[-1], 4)}


def cold_child(device: str) -> None:
    """새 프로세스 1회: import·로드·장치 이동·전체 임베딩·검색까지 (end-to-end cold)."""
    t0 = time.perf_counter()
    c0 = time.process_time()
    import torch
    from sentence_transformers import SentenceTransformer
    t_imp = time.perf_counter()
    m = SentenceTransformer(MODEL, local_files_only=True, device=device)
    if device == "cuda":
        torch.cuda.synchronize()
    t_load = time.perf_counter()
    docs = corpus()
    e = m.encode(docs, batch_size=64, convert_to_tensor=True, normalize_embeddings=True)
    q = m.encode(QUERIES, batch_size=64, convert_to_tensor=True, normalize_embeddings=True)
    top = torch.topk(q @ e.T, k=10, dim=1).indices.cpu()
    if device == "cuda":
        torch.cuda.synchronize()
    t_end = time.perf_counter()
    print(json.dumps({"device": device, "import_s": t_imp - t0, "load_to_device_s": t_load - t_imp,
                      "embed_search_s": t_end - t_load, "total_s": t_end - t0, "cpu_time_s": time.process_time() - c0,
                      "docs": len(docs), "top0": top[0].tolist(),
                      "vram_peak_mib": (torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else 0}))


def run_cold(device: str, runs: int) -> dict:
    rows = []
    for i in range(runs + 1):
        r = subprocess.run([sys.executable, "-X", "utf8", __file__, "--cold-child", device],
                           capture_output=True, text=True, timeout=900, cwd=str(ROOT))
        line = [x for x in r.stdout.splitlines() if x.startswith("{")]
        if r.returncode != 0 or not line:
            return {"error": (r.stderr or r.stdout)[-400:]}
        if i:  # 첫 회 워밍업(디스크 캐시) 제외
            rows.append(json.loads(line[-1]))
    out = {k: stats([r[k] for r in rows]) for k in ("total_s", "import_s", "load_to_device_s", "embed_search_s", "cpu_time_s")}
    out["docs"] = rows[0]["docs"]
    out["vram_peak_mib"] = round(max(r["vram_peak_mib"] for r in rows), 1)
    out["top0"] = rows[0]["top0"]
    return out


def warm(runs: int) -> dict:
    import torch
    from sentence_transformers import SentenceTransformer
    docs = corpus()
    res: dict = {"docs": len(docs)}
    embs = {}
    for dev in ("cpu", "cuda"):
        m = SentenceTransformer(MODEL, local_files_only=True, device=dev)
        times, cpu_t = [], []
        e = None
        for i in range(runs + 1):
            if dev == "cuda":
                torch.cuda.synchronize(); torch.cuda.reset_peak_memory_stats()
            t0, c0 = time.perf_counter(), time.process_time()
            e = m.encode(docs, batch_size=64, convert_to_tensor=True, normalize_embeddings=True)
            if dev == "cuda":
                torch.cuda.synchronize()
            if i:
                times.append(time.perf_counter() - t0); cpu_t.append(time.process_time() - c0)
        embs[dev] = e.float().cpu()
        res[f"embed_{dev}"] = stats(times) | {"cpu_time_median_s": round(statistics.median(cpu_t), 4)}
        if dev == "cuda":
            res["embed_cuda"]["vram_peak_mib"] = round(torch.cuda.max_memory_allocated() / 2**20, 1)
        del m
    cos = (embs["cpu"] * embs["cuda"]).sum(dim=1)
    res["embed_equal"] = {"min_cosine_cpu_vs_gpu": round(float(cos.min()), 6), "mean_cosine": round(float(cos.mean()), 6)}

    # 벡터 검색: 말뭉치 임베딩을 반복해 크기별(실제 크기 · 10배 · 100배) 측정 — GPU 는 전송 포함 end-to-end
    m = SentenceTransformer(MODEL, local_files_only=True, device="cpu")
    qv = m.encode(QUERIES, convert_to_tensor=True, normalize_embeddings=True).float().cpu()
    base = embs["cpu"]
    res["search"] = {}
    for mult in (1, 10, 100):
        E = base.repeat(mult, 1).contiguous()
        k = 10
        row = {"vectors": E.shape[0], "dim": E.shape[1]}
        for dev in ("cpu", "cuda"):
            times, cpu_t, idx = [], [], None
            for i in range(runs + 1):
                if dev == "cuda":
                    torch.cuda.synchronize()
                t0, c0 = time.perf_counter(), time.process_time()
                if dev == "cuda":
                    Eg, qg = E.to("cuda", non_blocking=False), qv.to("cuda")   # 전송 포함
                    idx = torch.topk(qg @ Eg.T, k=k, dim=1).indices.cpu()
                    torch.cuda.synchronize()
                else:
                    idx = torch.topk(qv @ E.T, k=k, dim=1).indices
                if i:
                    times.append(time.perf_counter() - t0); cpu_t.append(time.process_time() - c0)
            row[dev] = stats(times) | {"cpu_time_median_s": round(statistics.median(cpu_t), 4)}
            row[f"{dev}_idx"] = idx
        # 반복 복사본이라 같은 점수가 여러 색인에 있음 → 색인 대신 «원본 문단 번호» 집합으로 대조
        a = (row.pop("cpu_idx") % base.shape[0]).tolist()
        b = (row.pop("cuda_idx") % base.shape[0]).tolist()
        row["topk_same_docs"] = all(set(x) == set(y) for x, y in zip(a, b))
        res["search"][f"x{mult}"] = row
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--json", default="")
    ap.add_argument("--cold-child", default="")
    a = ap.parse_args()
    if a.cold_child:
        cold_child(a.cold_child)
        return 0
    import torch
    info = {"torch": torch.__version__, "cuda_available": torch.cuda.is_available(), "cuda": torch.version.cuda,
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
            "capability": list(torch.cuda.get_device_capability(0)) if torch.cuda.is_available() else None,
            "model": MODEL, "runs": a.runs}
    if not torch.cuda.is_available():
        print(json.dumps({"info": info, "verdict": "GPU 미지원 → CPU 유지"}, ensure_ascii=False)); return 0
    try:
        import psutil
        info["start"] = {"cpu_pct": psutil.cpu_percent(interval=1.0), "ram_pct": psutil.virtual_memory().percent} | smi()
    except ImportError:
        info["start"] = smi()
    out = {"info": info, "cold_cpu": run_cold("cpu", a.runs), "cold_cuda": run_cold("cuda", a.runs), "warm": warm(a.runs)}
    try:
        import psutil
        out["info"]["end"] = {"cpu_pct": psutil.cpu_percent(interval=1.0), "ram_pct": psutil.virtual_memory().percent} | smi()
    except ImportError:
        out["info"]["end"] = smi()
    out["cold_top0_same"] = out["cold_cpu"].get("top0") == out["cold_cuda"].get("top0")
    s = json.dumps(out, ensure_ascii=False, indent=1)
    print(s)
    if a.json:
        Path(a.json).write_text(s, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
