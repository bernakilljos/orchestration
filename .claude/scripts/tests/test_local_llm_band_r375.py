"""R375 LOCAL-LLM-MODS-COMPACT (2026-12-08 사용자 허락 · MODS 하드웨어 아래 한 줄) — 판정 정본 repair_sandbox.local_llm_status·local_llm_line.
등급 표시는 정책(display_tiers_b) · 판정은 PC 실측 입력 · 미측정 = ? · 설치 모델은 실제 크기 · 다운로드·실행 없음."""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402

POL = rs._policy()
NONE = {"models": [], "status": "none"}


def cm(total, free):
    return {"measured": True, "phys_total_gb": total, "phys_free_gb": free, "phys_percent": round((total - free) * 100 / total, 1)}


def marks(st):
    return [t["mark"] for t in st["tiers"]]


def test_tiers_come_from_policy_and_marks_follow_measured_memory():
    pol = copy.deepcopy(POL)
    pol["min_phys_free_gb"] = 1.0
    gpu = {"status": "none", "devices": []}
    # 16GB·여유 4GB: 7B(5.2 추정) 지금 X·총량 O = △ · 32B = ✕
    assert marks(rs.local_llm_status(pol, cm(15.7, 4.0), gpu, NONE, False)) == ["△", "△", "✕"]
    # 64GB·여유 40GB: 32B(20.2) 까지 지금 가능
    assert marks(rs.local_llm_status(pol, cm(64, 40), gpu, NONE, False)) == ["✓", "✓", "✓"]
    pol["local_llm"]["display_tiers_b"] = [3, 70]                    # 표시 등급은 정책 · 코드 고정 X
    assert [t["b"] for t in rs.local_llm_status(pol, cm(64, 40), gpu, NONE, False)["tiers"]] == [3, 70]


def test_gpu_vram_counts_and_shared_gpu_does_not_double_count():
    pol = copy.deepcopy(POL)
    pol["min_phys_free_gb"] = 1.0
    dedicated = {"status": "ok", "devices": [{"total_mb": 24576, "free_mb": 20480, "shared_memory": False}]}
    shared = {"status": "ok", "devices": [{"total_mb": 24576, "free_mb": 20480, "shared_memory": True}]}
    assert marks(rs.local_llm_status(pol, cm(15.7, 4.0), dedicated, NONE, False))[1] == "✓"   # 14B 9.4 ≤ 3 + 20
    assert marks(rs.local_llm_status(pol, cm(15.7, 4.0), shared, NONE, False))[1] == "△"
    unk = rs.local_llm_status(pol, cm(15.7, 4.0), {"status": "unknown"}, NONE, False)
    assert "GPU 미측정" in " ".join(unk["notes"])                                             # 0 으로 계산 · 근거 남김


def test_unmeasured_memory_or_bad_policy_is_unknown():
    assert set(marks(rs.local_llm_status(POL, {"measured": False}, {"status": "none"}, NONE, False))) == {"?"}
    bad = copy.deepcopy(POL)
    bad["local_llm"]["est_gb_per_b_param"] = "x"
    st = rs.local_llm_status(bad, cm(64, 40), {"status": "none"}, NONE, False)
    assert marks(st) == ["?"] and "정책" in st["notes"][0]


def test_installed_model_uses_real_size_and_line_text(tmp_path):
    root = tmp_path / "m"
    (root / "blobs").mkdir(parents=True)
    (root / "blobs" / "sha256-cfg").write_text(json.dumps({"model_type": "14.8B", "file_type": "Q8_0"}), encoding="utf-8")
    man = root / "manifests" / "registry.ollama.ai" / "library" / "qwen" / "14b"
    man.parent.mkdir(parents=True)
    man.write_text(json.dumps({"config": {"digest": "sha256:cfg"},
                               "layers": [{"mediaType": "application/vnd.ollama.image.model", "size": 15 * 2 ** 30}]}), encoding="utf-8")
    pol = copy.deepcopy(POL)
    pol["local_llm"]["gguf_dirs"] = []
    found = rs.local_llm_models(pol, home=tmp_path, env={"OLLAMA_MODELS": str(root)})
    assert found["status"] == "ok" and found["models"][0]["params_b"] == 14.8 and found["models"][0]["quant"] == "Q8_0"
    st = rs.local_llm_status(pol, cm(15.7, 4.0), {"status": "none"}, found, True)
    t14 = st["tiers"][1]
    assert t14["installed"] and t14["basis"] == "설치 모델 실측 크기" and t14["need_gb"] == 16.0 and t14["mark"] == "✕"   # Q8 15GB > 16GB 총량-여유
    assert rs.local_llm_line(st) == "7B △ · 14B ✕ · 32B ✕ │ 끔 · 설치 1 · 실행 중"
    assert rs.local_llm_line(rs.local_llm_status(pol, cm(15.7, 4.0), {"status": "none"}, NONE, False)).endswith("│ 끔 · 미설치")


def test_no_models_dir_is_none_not_unknown(tmp_path):
    pol = copy.deepcopy(POL)
    pol["local_llm"]["gguf_dirs"] = ["~/nope"]
    assert rs.local_llm_models(pol, home=tmp_path, env={})["status"] == "none"
