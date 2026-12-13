"""R375 2026-12-14: GPU 상태 탐지 및 admission 테스트.
정본: lib/repair_sandbox.gpu_status · gpu_admission
여러 GPU 샘플·CIM 4GB 상한 케이스·unknown 상태·admission 경계값"""
import sys
from pathlib import Path
import subprocess
from typing import Optional

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402

POL = rs._policy()


def fake_nvidia_smi_pass_single_8gb():
    """정상 NVIDIA GPU 1개 (8GB) — nvidia-smi 출력 모사."""
    return subprocess.CompletedProcess(
        args=[], returncode=0, stdout="NVIDIA GeForce RTX 4080,8192,2048,45\n", stderr=""
    )


def fake_nvidia_smi_pass_dual_16gb():
    """NVIDIA GPU 2개 (각 16GB) — nvidia-smi 출력 모사."""
    return subprocess.CompletedProcess(
        args=[], returncode=0,
        stdout="NVIDIA H100,16384,4096,30\nNVIDIA A100,16384,8192,60\n",
        stderr=""
    )


def fake_nvidia_smi_fail():
    """nvidia-smi 실패 (커맨드 없음)."""
    return subprocess.CompletedProcess(
        args=[], returncode=127, stdout="", stderr="command not found"
    )


def fake_cim_single_amd_4gb():
    """Windows CIM 출력 — AMD GPU 1개 (정상 용량)."""
    return subprocess.CompletedProcess(
        args=[], returncode=0,
        stdout="AMD Radeon RX 7900 XTX|17179869184\n",  # 16GB
        stderr=""
    )


def fake_cim_intel_igpu_suspicious_cap():
    """Windows CIM — Intel 통합GPU (4GB 상한 의심 — AdapterRAM cap)."""
    return subprocess.CompletedProcess(
        args=[], returncode=0,
        stdout="Intel(R) UHD Graphics 770|4294967295\n",  # 32비트 상한
        stderr=""
    )


def fake_cim_multiple_devices():
    """Windows CIM — 여러 디바이스 (일부 정상·일부 의심)."""
    return subprocess.CompletedProcess(
        args=[], returncode=0,
        stdout=(
            "NVIDIA GeForce RTX 3060|12884901888\n"  # 12GB
            "Intel Iris Xe Graphics|2147483648\n"     # 2GB (의심 아님)
            "AMD Radeon|4294967295\n"                 # 32비트 상한
        ),
        stderr=""
    )


def fake_ps_timeout():
    """PowerShell 타임아웃."""
    raise subprocess.TimeoutExpired("powershell", timeout=10)


class TestGpuStatusNvidiaSmi:
    """NVIDIA nvidia-smi 경로 테스트."""

    def test_single_gpu_8gb_nvidia_ok(self, monkeypatch):
        """정상 NVIDIA GPU 1개 (8GB) 탐지."""
        import shutil as stdlib_shutil
        monkeypatch.setattr(stdlib_shutil, "which", lambda x: "/usr/bin/nvidia-smi" if x == "nvidia-smi" else None)
        result = rs.gpu_status(run=lambda *a, **k: fake_nvidia_smi_pass_single_8gb())

        assert result["status"] == "ok"
        assert len(result["devices"]) == 1
        dev = result["devices"][0]
        assert dev["vendor"] == "nvidia"
        assert dev["name"] == "NVIDIA GeForce RTX 4080"
        assert dev["total_mb"] == 8192
        assert dev["used_mb"] == 2048
        assert dev["free_mb"] == 6144
        assert dev["util_pct"] == 45
        assert dev["source"] == "nvidia-smi"
        assert dev["status"] == "ok"
        assert dev["shared_memory"] is False

    def test_dual_gpu_16gb_each(self, monkeypatch):
        """NVIDIA GPU 2개 (각 16GB) 탐지."""
        monkeypatch.setattr(rs.shutil, "which", lambda x: "/usr/bin/nvidia-smi" if x == "nvidia-smi" else None)
        result = rs.gpu_status(run=lambda *a, **k: fake_nvidia_smi_pass_dual_16gb())

        assert result["status"] == "ok"
        assert len(result["devices"]) == 2
        assert result["devices"][0]["total_mb"] == 16384
        assert result["devices"][0]["util_pct"] == 30
        assert result["devices"][1]["used_mb"] == 8192
        assert result["devices"][1]["util_pct"] == 60

    def test_nvidia_smi_not_found_fallback_to_cim(self, monkeypatch):
        """nvidia-smi 없음 → CIM fallback."""
        monkeypatch.setattr(rs.shutil, "which", lambda x: None)
        # Windows 환경만 CIM 작동
        result = rs.gpu_status(run=lambda *a, **k: fake_cim_single_amd_4gb(), windows=True)

        assert result["status"] == "ok"
        assert result["devices"][0]["source"] == "cim"
        assert result["devices"][0]["vendor"] == "amd"


class TestGpuStatusCim:
    """Windows CIM 경로 테스트 (PowerShell)."""

    def test_cim_amd_gpu_16gb_ok(self, monkeypatch):
        """CIM: AMD GPU (16GB) 정상 용량."""
        monkeypatch.setattr(rs.shutil, "which", lambda x: None)  # nvidia-smi 없음
        result = rs.gpu_status(run=lambda *a, **k: fake_cim_single_amd_4gb(), windows=True)

        assert result["status"] == "ok"
        assert len(result["devices"]) == 1
        dev = result["devices"][0]
        assert dev["vendor"] == "amd"
        assert dev["total_mb"] == 16384
        assert dev["source"] == "cim"
        assert dev["status"] == "ok"
        # CIM 에선 used/free/util 미확인 (-1)
        assert dev["used_mb"] == -1
        assert dev["util_pct"] == -1

    def test_cim_intel_igpu_4gb_suspicious_cap(self, monkeypatch):
        """CIM: Intel 통합GPU 4GB 상한 감지 → status=unknown."""
        monkeypatch.setattr(rs.shutil, "which", lambda x: None)
        result = rs.gpu_status(run=lambda *a, **k: fake_cim_intel_igpu_suspicious_cap(), windows=True)

        assert result["status"] == "ok"
        assert len(result["devices"]) == 1
        dev = result["devices"][0]
        assert dev["vendor"] == "intel"
        assert dev["status"] == "unknown"  # 4GB 상한 감지
        assert dev["shared_memory"] is True  # Intel = 통합GPU
        assert "4GB 상한 감지" in result["reason"]

    def test_cim_mixed_devices_some_suspicious(self, monkeypatch):
        """CIM: 여러 디바이스 중 일부만 의심 (4GB 상한)."""
        monkeypatch.setattr(rs.shutil, "which", lambda x: None)
        result = rs.gpu_status(run=lambda *a, **k: fake_cim_multiple_devices(), windows=True)

        assert result["status"] == "ok"
        assert len(result["devices"]) == 3
        # NVIDIA: 정상
        assert result["devices"][0]["vendor"] == "nvidia"
        assert result["devices"][0]["total_mb"] == 12288
        assert result["devices"][0]["status"] == "ok"
        # Intel: 정상 (2GB)
        assert result["devices"][1]["vendor"] == "intel"
        assert result["devices"][1]["total_mb"] == 2048
        assert result["devices"][1]["status"] == "ok"
        # AMD: 의심 (32비트 상한)
        assert result["devices"][2]["vendor"] == "amd"
        assert result["devices"][2]["status"] == "unknown"


class TestGpuStatusNone:
    """GPU 없음 또는 감지 불가 테스트."""

    def test_no_gpu_nvidia_smi_absent_cim_absent(self, monkeypatch):
        """nvidia-smi 없음 + 비-Windows 환경 → GPU 없음."""
        monkeypatch.setattr(rs.shutil, "which", lambda x: None)
        result = rs.gpu_status(windows=False)

        assert result["status"] == "none"
        assert len(result["devices"]) == 0
        assert "GPU 미검출" in result["reason"]

    def test_nvidia_smi_error_no_fallback(self, monkeypatch):
        """nvidia-smi 존재하지만 실패 + 비-Windows → unknown."""
        monkeypatch.setattr(rs.shutil, "which", lambda x: "/usr/bin/nvidia-smi" if x == "nvidia-smi" else None)
        result = rs.gpu_status(run=lambda *a, **k: fake_nvidia_smi_fail(), windows=False)

        # 12-14 메인 검증: nvidia-smi 가 있는데 실패 = 조회 실패 = UNKNOWN (GPU 없음 아님 · 지시 «조회 실패 구분»)
        assert result["status"] == "unknown" and "조회 실패" in result["reason"]


class TestGpuAdmission:
    """GPU admission 테스트 (VRAM·util 임계값)."""

    def test_admission_allowed_sufficient_vram_and_util(self, monkeypatch):
        """GPU 충분: (2048 + 2000) / 8192 = 49.4% < 80%, util 45 < 80%."""
        status = {
            "status": "ok",
            "devices": [{
                "vendor": "nvidia",
                "name": "RTX 4080",
                "total_mb": 8192,
                "used_mb": 2048,
                "util_pct": 45,
                "shared_memory": False,
                "source": "nvidia-smi",
                "status": "ok"
            }],
            "reason": "test"
        }
        result = rs.gpu_admission(est_vram_mb=2000.0, pol=POL, status=status)

        assert result["allowed"] is True
        assert result["level"] == "ok"
        assert result["would_use_pct"] == 49.4
        assert "RTX 4080" in result["device"]

    def test_admission_denied_vram_exceeds_threshold(self):
        """GPU 혼잡: (8000 + 2000) / 8192 = 122% > 80%."""
        status = {
            "status": "ok",
            "devices": [{
                "vendor": "nvidia",
                "name": "RTX 4080",
                "total_mb": 8192,
                "used_mb": 8000,
                "util_pct": 60,
                "shared_memory": False,
                "source": "nvidia-smi",
                "status": "ok"
            }],
            "reason": "test"
        }
        result = rs.gpu_admission(est_vram_mb=2000.0, pol=POL, status=status)

        assert result["allowed"] is False
        assert result["level"] == "constrained"

    def test_admission_denied_util_exceeds_threshold(self):
        """GPU 혼잡: util 90% > 80%."""
        status = {
            "status": "ok",
            "devices": [{
                "vendor": "nvidia",
                "name": "RTX 4080",
                "total_mb": 8192,
                "used_mb": 2000,
                "util_pct": 90,
                "shared_memory": False,
                "source": "nvidia-smi",
                "status": "ok"
            }],
            "reason": "test"
        }
        result = rs.gpu_admission(est_vram_mb=1000.0, pol=POL, status=status)

        assert result["allowed"] is False
        assert result["level"] == "constrained"

    def test_admission_allowed_dual_gpu_second_ok(self):
        """두 GPU: 첫 번째 혼잡 → 두 번째 사용 가능."""
        status = {
            "status": "ok",
            "devices": [
                {
                    "vendor": "nvidia",
                    "name": "GPU0",
                    "total_mb": 8192,
                    "used_mb": 7500,  # 거의 가득
                    "util_pct": 95,
                    "shared_memory": False,
                    "source": "nvidia-smi",
                    "status": "ok"
                },
                {
                    "vendor": "nvidia",
                    "name": "GPU1",
                    "total_mb": 8192,
                    "used_mb": 1000,
                    "util_pct": 20,
                    "shared_memory": False,
                    "source": "nvidia-smi",
                    "status": "ok"
                }
            ],
            "reason": "test"
        }
        result = rs.gpu_admission(est_vram_mb=2000.0, pol=POL, status=status)

        assert result["allowed"] is True
        assert "GPU1" in result["device"]

    def test_admission_cim_unknown_vram_skipped(self):
        """CIM (source=cim): used_mb=-1 (미확인) → 계산 불가 → 미측정 unknown (8701ada5 판정: 혼잡 constrained 와 구분)."""
        status = {
            "status": "ok",
            "devices": [{
                "vendor": "amd",
                "name": "AMD GPU",
                "total_mb": 16384,
                "used_mb": -1,  # CIM 미확인
                "util_pct": -1,
                "shared_memory": False,
                "source": "cim",
                "status": "ok"
            }],
            "reason": "test"
        }
        result = rs.gpu_admission(est_vram_mb=2000.0, pol=POL, status=status)

        assert result["allowed"] is False
        assert result["level"] == "unknown"

    def test_admission_none_no_gpu(self):
        """GPU 없음 → allowed=False, level='none'."""
        status = {"status": "none", "devices": [], "reason": "no gpu"}
        result = rs.gpu_admission(est_vram_mb=2000.0, pol=POL, status=status)

        assert result["allowed"] is False
        assert result["level"] == "none"
        assert "CPU 경로" in result["reason"]

    def test_admission_unknown_status(self):
        """GPU 상태 미확인 → allowed=False, level='unknown'."""
        status = {"status": "unknown", "devices": [], "reason": "detection failed"}
        result = rs.gpu_admission(est_vram_mb=2000.0, pol=POL, status=status)

        assert result["allowed"] is False
        assert result["level"] == "unknown"
        assert "미확인" in result["reason"]

    def test_admission_boundary_exactly_at_threshold(self):
        """경계값: (2048 + 6144) / 8192 = 100% == 80%? NO, > 80%."""
        status = {
            "status": "ok",
            "devices": [{
                "vendor": "nvidia",
                "name": "RTX",
                "total_mb": 8192,
                "used_mb": 2048,
                "util_pct": 80,  # 정확히 임계값
                "shared_memory": False,
                "source": "nvidia-smi",
                "status": "ok"
            }],
            "reason": "test"
        }
        # est 를 (8192 - 2048) * 80 / 100 = 4915.2 로 설정 → (2048+4915.2)/8192 ≈ 86.3% > 80%
        result = rs.gpu_admission(est_vram_mb=4915.0, pol=POL, status=status)

        assert result["allowed"] is False

    def test_admission_just_below_threshold(self):
        """VRAM 임계값 직전: 79.9% < 80%."""
        status = {
            "status": "ok",
            "devices": [{
                "vendor": "nvidia",
                "name": "RTX",
                "total_mb": 10000,
                "used_mb": 2000,
                "util_pct": 50,
                "shared_memory": False,
                "source": "nvidia-smi",
                "status": "ok"
            }],
            "reason": "test"
        }
        # (2000 + 7980) / 10000 = 99.8%? NO, 테스트 간단히: 79.9% = (7990 / 10000) * 100
        # est = 7990 - 2000 = 5990
        result = rs.gpu_admission(est_vram_mb=5990.0, pol=POL, status=status)

        assert result["allowed"] is True
        assert result["would_use_pct"] < 80.0


class TestAgentCountsOutputIncludesGpu:
    """agent-counts CLI 출력에 gpu 필드 포함 확인."""

    def test_agent_counts_includes_gpu_field(self):
        """실제 agent-counts CLI 출력에 gpu 키 · 기존 키(subagent·multiagent·volumes) 유지."""
        import json as _json
        import subprocess as _sp
        import sys as _sys
        r = _sp.run([_sys.executable, "-X", "utf8", str(Path(rs.__file__)), "agent-counts"], capture_output=True,
                    text=True, encoding="utf-8", timeout=120)
        d = _json.loads(r.stdout)
        assert {"subagent", "multiagent", "volumes", "gpu"} <= set(d)
        assert d["gpu"]["status"] in ("ok", "none", "unknown")
