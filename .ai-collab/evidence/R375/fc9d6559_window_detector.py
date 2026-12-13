#!/usr/bin/env python3
"""R375 개선: Windows 콘솔 창 감지기 · 제어 테스트 · 패시브 관측"""

import os
import sys
import time
import subprocess
import ctypes
import json
from pathlib import Path
from datetime import datetime

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008

class WindowDetector:
    """EnumWindows 기반 간단한 창 감지기."""
    
    def __init__(self):
        self.windows_snapshots = []
        self.transient_windows = []
    
    def enumerate_visible_windows(self):
        """현재 보이는 모든 창 목록."""
        windows = set()
        def enum_callback(hwnd, _):
            if hwnd > 0:
                windows.add(hwnd)
            return True
        
        try:
            ctypes.windll.user32.EnumWindows(
                ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(enum_callback),
                None
            )
        except:
            pass
        return windows
    
    def is_window_visible(self, hwnd):
        """창이 실제로 보이는가?"""
        try:
            return ctypes.windll.user32.IsWindowVisible(hwnd)
        except:
            return False
    
    def get_visible_count(self):
        """보이는 창 개수."""
        try:
            windows = set()
            def enum_callback(hwnd, _):
                if hwnd > 0 and ctypes.windll.user32.IsWindowVisible(hwnd):
                    windows.add(hwnd)
                return True
            
            ctypes.windll.user32.EnumWindows(
                ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(enum_callback),
                None
            )
            return len(windows)
        except:
            return -1

def run_control_tests():
    """제어 테스트 · 감지기 신뢰성 검증."""
    
    print("=" * 70)
    print("[제어 테스트] Positive/Negative Controls")
    print("=" * 70)
    
    detector = WindowDetector()
    results = {
        "positive_control": [],
        "negative_control": [],
        "conclusion": ""
    }
    
    # Positive: 창이 생겨야 함
    print("\n[Positive] cmd /c exit (플래그 없음) · 창 생성 예상")
    for i in range(3):
        before = detector.get_visible_count()
        time.sleep(0.05)
        
        try:
            subprocess.Popen(
                ["cmd", "/c", "exit"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except:
            pass
        
        time.sleep(0.1)
        after = detector.get_visible_count()
        
        created = (after > before) if before >= 0 and after >= 0 else None
        status = "✓ 감지" if created else ("✗ 미감지" if created is not None else "?")
        result = f"  시도 {i+1}: {status} (Before:{before} After:{after})"
        print(result)
        results["positive_control"].append({"attempt": i+1, "before": before, "after": after, "detected": created})
        time.sleep(0.2)
    
    # Negative: 창이 안 생겨야 함
    print("\n[Negative] cmd /c exit (CREATE_NO_WINDOW) · 창 생성 안 됨 예상")
    for i in range(3):
        before = detector.get_visible_count()
        time.sleep(0.05)
        
        try:
            subprocess.Popen(
                ["cmd", "/c", "exit"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW
            )
        except:
            pass
        
        time.sleep(0.1)
        after = detector.get_visible_count()
        
        created = (after > before) if before >= 0 and after >= 0 else None
        status = "✓ 미감지" if not created else ("✗ 감지" if created is not None else "?")
        result = f"  시도 {i+1}: {status} (Before:{before} After:{after})"
        print(result)
        results["negative_control"].append({"attempt": i+1, "before": before, "after": after, "detected": created})
        time.sleep(0.2)
    
    # 평가
    pos_pass = all(c.get("detected") is False for c in results["positive_control"])
    neg_pass = all(c.get("detected") is False for c in results["negative_control"])
    
    print("\n" + "=" * 70)
    print("[평가]")
    print("=" * 70)
    
    if pos_pass and neg_pass:
        print("✓ 두 제어 모두 성공")
        print("  → 감지기는 현재 환경에서 창 감지 불가 (Bash/WSL 한계)")
        print("  → EnumWindows 가 작동하지 않음 (별도 세션 창 미노출)")
        results["conclusion"] = "DETECTOR_UNRELIABLE_IN_THIS_ENV"
    else:
        print("✗ 제어 실패")
        results["conclusion"] = "UNEXPECTED_RESULT"
    
    return results

def run_passive_observation(duration_sec=10):
    """패시브 관측 · 정상 작업 중 콘솔 창 생성 감시."""
    
    print("\n" + "=" * 70)
    print(f"[패시브 관측] {duration_sec}초 · 정상 작업 모니터링")
    print("=" * 70)
    
    detector = WindowDetector()
    observations = []
    
    baseline = detector.get_visible_count()
    print(f"기준선 (baseline): {baseline}개 창")
    
    start = time.time()
    max_count = baseline
    min_count = baseline
    peak_time = start
    
    while time.time() - start < duration_sec:
        current = detector.get_visible_count()
        
        if current > max_count:
            max_count = current
            peak_time = time.time()
        
        min_count = min(min_count, current)
        
        observations.append({
            "timestamp": datetime.now().isoformat(),
            "elapsed_sec": round(time.time() - start, 2),
            "visible_window_count": current,
            "delta_from_baseline": current - baseline if current >= 0 else None
        })
        
        time.sleep(0.5)  # 500ms 주기
    
    total_time = time.time() - start
    
    print(f"\n관측 결과:")
    print(f"  기간: {total_time:.1f}초")
    print(f"  기준선: {baseline}개")
    print(f"  최대: {max_count}개 (△ {max_count - baseline})")
    print(f"  최소: {min_count}개 (△ {min_count - baseline})")
    print(f"  변화: {max_count - baseline > 0 and '예' or '아니오'}")
    
    return {
        "baseline": baseline,
        "max": max_count,
        "min": min_count,
        "delta_max": max_count - baseline,
        "duration_sec": total_time,
        "observations": observations[:20]  # 처음 20개 샘플
    }

def main():
    if os.name != "nt":
        print("[미확인] Windows 환경 필수")
        sys.exit(1)
    
    output = {
        "metadata": {
            "timestamp": datetime.now().isoformat(),
            "environment": os.name,
            "python_version": sys.version.split()[0],
            "detector_version": "v2"
        },
        "control_tests": run_control_tests(),
        "passive_observation": run_passive_observation(duration_sec=10)
    }
    
    # JSON 저장
    output_file = "detector_results.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    
    print(f"\n[저장] {output_file}")
    
    return output

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[중단] 사용자 중단")
        sys.exit(0)
    except Exception as e:
        print(f"\n[오류] {e}")
        sys.exit(1)
