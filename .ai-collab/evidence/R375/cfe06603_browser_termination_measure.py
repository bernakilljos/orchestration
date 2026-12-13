#!/usr/bin/env python3
"""
R375 cfe06603 — Headless Chrome Termination Measurement (Minimal Version)
"""

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass


def run_scenario(scenario_name: str, url: str, extra_args: List[str] = None) -> Dict[str, Any]:
    """
    Run capture-browser-errors.py with a scenario and measure chromium cleanup.
    """
    result = {
        "scenario": scenario_name,
        "url": url,
        "timestamp": datetime.now().isoformat(),
        "exit_code": None,
        "duration": 0.0,
        "error": None,
    }

    script_path = Path(r"C:\work\orchestration_v1\.claude\worktrees\agent-abed5cbc4b2ef078d\.claude\scripts\capture-browser-errors.py")

    cmd = [sys.executable, str(script_path), url]
    if extra_args:
        cmd.extend(extra_args)

    try:
        start_time = time.time()

        print(f"    Running: {' '.join(cmd[:3])}...", flush=True)

        # Start and wait for process using subprocess.run
        process_result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
        )

        result["exit_code"] = process_result.returncode
        stdout = process_result.stdout
        result["duration"] = time.time() - start_time

        # Parse output for summary
        if "[✓] Results saved" in stdout:
            result["status"] = "COMPLETED"
        elif result["exit_code"] != 0:
            result["status"] = "FAILED"
        else:
            result["status"] = "UNKNOWN"

        print(f"    Exit: {result['exit_code']}, Duration: {result['duration']:.1f}s, Status: {result['status']}", flush=True)

    except subprocess.TimeoutExpired:
        process.kill()
        result["error"] = "TIMEOUT"
        print(f"    TIMEOUT after 15s", flush=True)
    except Exception as e:
        result["error"] = str(e)
        print(f"    ERROR: {e}", flush=True)

    return result


def main():
    """Run all measurement scenarios."""
    print("[*] R375 cfe06603 — Browser Termination Measurement", flush=True)
    print(f"[*] Python {sys.version.split()[0]}", flush=True)

    try:
        from importlib.metadata import version
        pw_version = version("playwright")
        print(f"[*] Playwright {pw_version}", flush=True)
    except ImportError:
        print("[ERROR] Playwright not installed", flush=True)
        sys.exit(1)

    print("", flush=True)

    measurements = []

    # Create temporary HTML file
    import tempfile
    temp_html = tempfile.NamedTemporaryFile(mode='w', suffix='.html', delete=False, encoding='utf-8')
    temp_html.write("<html><body><h1>Test Page</h1></body></html>")
    temp_html.close()
    file_url = f"file:///{temp_html.name.replace(chr(92), '/')}"

    try:
        # Scenario 1: Normal run with file:// URL
        print(f"\n[SCENARIO 1] Normal run on local file", flush=True)
        for i in range(2):
            print(f"  Iteration {i+1}...", flush=True)
            result = run_scenario(
                "normal_run",
                file_url,
                extra_args=["--timeout", "5"],
            )
            measurements.append(result)
            time.sleep(0.5)

        # Scenario 2: Exception path (invalid URL scheme)
        print("\n[SCENARIO 2] Exception path (invalid URL scheme)", flush=True)
        for i in range(2):
            print(f"  Iteration {i+1}...", flush=True)
            result = run_scenario(
                "exception_path",
                "ftp://invalid.example.com",
                extra_args=["--timeout", "5"],
            )
            measurements.append(result)
            time.sleep(0.5)

    finally:
        # Clean up temp file
        try:
            import os
            os.unlink(temp_html.name)
        except:
            pass

    # Save results to JSON
    output_file = Path(r"C:\work\orchestration_v1\.claude\worktrees\agent-abed5cbc4b2ef078d\.claude\logs") / f"cfe06603_measurements_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(measurements, f, indent=2, ensure_ascii=False)

    print(f"\n[✓] Measurements saved to {output_file}", flush=True)

    # Print summary
    print("\n" + "="*70, flush=True)
    print("SUMMARY", flush=True)
    print("="*70, flush=True)

    for scenario_name in ["normal_run", "exception_path"]:
        scenario_results = [m for m in measurements if m["scenario"] == scenario_name]
        if not scenario_results:
            continue

        print(f"\n{scenario_name.upper()}:", flush=True)
        for i, result in enumerate(scenario_results, 1):
            print(f"  Run {i}: {result['status']}, exit={result['exit_code']}, duration={result['duration']:.1f}s", flush=True)


if __name__ == "__main__":
    main()
