#!/usr/bin/env python3
"""R375 476974b7 운영 메트릭 집계 — 최종 보고서 (read-only).

분모 정의 (SoT: state_db.py):
1. 접수 (enqueued): spool_dir 의 대기 이벤트 — .json + .inflight (failed/held/unknown 보관 제외)
2. 커밋 (committed): hook_spool_applied 행 (실제 DB 반영 증거)
3. 유실 (lost): enqueued but never committed (event_id 불일치)
4. 중복 (duplicates): same event_id > 1회 적용
5. 순서 (out-of-order): ordered stream 에서 seq 순서 역행
6. 운영 예산: spool 크기, retry 큐 크기, batch sizes, latency

제약: 운영 마이그레이션 금지 (C1 판정).
"""
import sqlite3
import json
import os
from pathlib import Path
from datetime import datetime
from collections import defaultdict

DB_PATH = r"C:\work\orchestration_v1\.claude\state\orca.db"
SPOOL_DIR = Path(r"C:\work\orchestration_v1\.claude\state\hook-db-spool.d")
LEGACY_SPOOL = Path(DB_PATH).parent / "hook-db-spool.jsonl"

class Aggregator:
    def __init__(self):
        self.conn = None
        self.report = {}
        self.errors = []
        self.measurements = []

    def connect(self):
        """read-only SQLite 연결."""
        try:
            self.conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
            self.conn.row_factory = sqlite3.Row
            return True
        except sqlite3.OperationalError as e:
            self.errors.append(f"DB 연결 실패: {e}")
            return False

    def measure(self, name: str, value, source: str, notes: str = ""):
        """측정값 기록."""
        self.measurements.append({
            "metric": name,
            "value": value,
            "source": source,
            "notes": notes,
            "timestamp": datetime.now().isoformat(),
        })

    def count_spool_enqueued(self):
        """접수 분모 (enqueued): spool_dir 의 대기 이벤트."""
        result = {
            "independent_json": 0,
            "ordered_json": 0,
            "intake_json": 0,
            "inflight": 0,
            "total": 0,
            "source": "spool_dir 직접 나열",
        }

        if not SPOOL_DIR.exists():
            self.measure("enqueued_total", 0, "spool_dir missing", "폴더 없음")
            return result

        try:
            for entry in os.scandir(SPOOL_DIR):
                if not entry.is_file():
                    continue
                name = entry.name

                if name.endswith(".json"):
                    if name.startswith("o~"):
                        result["ordered_json"] += 1
                    elif name.startswith("i~"):
                        result["intake_json"] += 1
                    else:
                        result["independent_json"] += 1
                elif name.endswith(".inflight"):
                    result["inflight"] += 1

            result["total"] = (
                result["independent_json"] + result["ordered_json"] +
                result["intake_json"] + result["inflight"]
            )
            self.measure("enqueued_total", result["total"], "spool_dir 파일 count",
                        f"o~: {result['ordered_json']}, i~: {result['intake_json']}, "
                        f"independent: {result['independent_json']}, inflight: {result['inflight']}")

        except OSError as e:
            self.errors.append(f"spool_dir 읽기 실패: {e}")

        return result

    def count_hook_spool_applied(self):
        """커밋 분모 (committed): hook_spool_applied 행."""
        result = {
            "total": 0,
            "by_kind": {},
            "duplicates": [],
            "source": "orca.db:hook_spool_applied",
            "error": None,
        }

        if not self.conn:
            result["error"] = "DB 미연결"
            return result

        try:
            cur = self.conn.cursor()

            # 표 존재 확인
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='hook_spool_applied'"
            )
            if not cur.fetchone():
                result["error"] = "hook_spool_applied 표 없음"
                self.measure("committed_total", 0, "hook_spool_applied missing",
                            "표 없음 → ACK 0")
                return result

            # 전체 count
            cur.execute("SELECT COUNT(*) FROM hook_spool_applied")
            result["total"] = cur.fetchone()[0]
            self.measure("committed_total", result["total"], "orca.db 직접 SELECT COUNT(*)")

            # 종류별·중복 분석
            cur.execute("""
                SELECT event_id, COUNT(*) as cnt, kind
                FROM hook_spool_applied
                GROUP BY event_id
                ORDER BY cnt DESC, event_id
            """)

            duplicates = []
            for row in cur.fetchall():
                event_id = row[0]
                cnt = row[1]
                kind = row[2] or "unknown"

                if kind not in result["by_kind"]:
                    result["by_kind"][kind] = 0
                result["by_kind"][kind] += 1

                if cnt > 1:
                    duplicates.append({
                        "event_id": event_id,
                        "count": cnt,
                        "kind": kind,
                    })

            result["duplicates"] = duplicates
            if duplicates:
                self.measure("duplicates_count", len(duplicates),
                            "hook_spool_applied GROUP BY event_id",
                            f"중복 이벤트 {len(duplicates)}개")

        except sqlite3.OperationalError as e:
            result["error"] = str(e)
            self.errors.append(f"hook_spool_applied 조회 실패: {e}")

        return result

    def count_lost_events(self, enqueued_total: int, applied_event_ids: list) -> dict:
        """유실 분석 (lost): enqueued but never committed."""
        result = {
            "lost_count": 0,
            "lost_examples": [],
            "source": "spool_dir 파일 vs hook_spool_applied",
        }

        if not SPOOL_DIR.exists():
            return result

        applied_set = set(applied_event_ids)
        lost_list = []

        try:
            for entry in os.scandir(SPOOL_DIR):
                if not entry.is_file() or not entry.name.endswith(".json"):
                    continue

                name = entry.name

                # event_id 추출
                if name.startswith("o~") or name.startswith("i~"):
                    # o~stream~seq~id.json or i~stream~ts~id.json
                    # 마지막 ~ 다음이 event_id (+ .json)
                    parts = name.rsplit("~", 1)
                    if len(parts) == 2:
                        eid = parts[1][:-5]  # .json 제거
                    else:
                        continue
                else:
                    # 독립 이벤트: 파일명 = event_id
                    eid = name[:-5]

                if eid not in applied_set:
                    lost_list.append({
                        "file": name,
                        "event_id": eid,
                    })

            result["lost_count"] = len(lost_list)
            result["lost_examples"] = lost_list[:10]

            if result["lost_count"] > 0:
                self.measure("lost_events_count", result["lost_count"],
                            "spool_dir 파일 중 hook_spool_applied 에 없는 event_id",
                            f"{result['lost_count']}개 유실")
            else:
                self.measure("lost_events_count", 0, "spool_dir vs hook_spool_applied",
                            "유실 0 (접수=커밋)")

        except OSError as e:
            self.errors.append(f"유실 분석 실패: {e}")

        return result

    def analyze_spool_budget(self) -> dict:
        """운영 예산: spool 크기, retry, batch, latency."""
        result = {
            "spool_dir_mb": 0.0,
            "spool_file_count": 0,
            "retry_waiting": 0,
            "blocked_streams": [],
            "held_errors": 0,
            "failed_errors": 0,
            "unknown_errors": 0,
            "source": "spool_dir + 하위폴더",
        }

        if not SPOOL_DIR.exists():
            self.measure("spool_budget_mb", 0.0, "spool_dir missing", "폴더 없음")
            return result

        try:
            # spool 크기
            total_size = 0
            for entry in os.scandir(SPOOL_DIR):
                if entry.is_file():
                    total_size += entry.stat().st_size
                    result["spool_file_count"] += 1

            result["spool_dir_mb"] = total_size / (1024 * 1024)
            self.measure("spool_budget_mb", round(result["spool_dir_mb"], 2),
                        "spool_dir 크기", f"{result['spool_file_count']}개 파일")

            # attempts/ (재시도 대기)
            attempts_dir = SPOOL_DIR / "attempts"
            if attempts_dir.exists():
                result["retry_waiting"] = sum(1 for e in attempts_dir.iterdir() if e.is_file())
                if result["retry_waiting"] > 0:
                    self.measure("retry_waiting_count", result["retry_waiting"],
                                "attempts/ 폴더", f"{result['retry_waiting']}개 재시도 중")

            # blocked/ (막힌 흐름)
            blocked_dir = SPOOL_DIR / "blocked"
            if blocked_dir.exists():
                result["blocked_streams"] = [
                    f.name[:-5] for f in blocked_dir.iterdir() if f.name.endswith(".json")
                ]
                if result["blocked_streams"]:
                    self.measure("blocked_streams_count", len(result["blocked_streams"]),
                                "blocked/ 폴더", f"{result['blocked_streams']}")

            # 하위폴더 (격리된 에러)
            for sub in ("held", "failed", "unknown"):
                sub_dir = SPOOL_DIR / sub
                if sub_dir.exists():
                    count = sum(1 for e in sub_dir.iterdir() if e.is_file() and not e.name.endswith(".error.json"))
                    result[f"{sub}_errors"] = count
                    if count > 0:
                        self.measure(f"{sub}_errors_count", count,
                                    f"{sub}/ 폴더", f"{count}개 격리됨")

        except OSError as e:
            self.errors.append(f"예산 분석 실패: {e}")

        return result

    def generate_report(self):
        """최종 보고서 생성."""
        if not self.connect():
            return self.errors

        # 1. 접수 분모
        enqueued = self.count_spool_enqueued()

        # 2. 커밋 분모 + ACK
        applied = self.count_hook_spool_applied()
        applied_eids = []
        if not applied.get("error"):
            try:
                cur = self.conn.cursor()
                cur.execute("SELECT event_id FROM hook_spool_applied")
                applied_eids = [r[0] for r in cur.fetchall()]
            except:
                pass

        # 3. 유실
        lost = self.count_lost_events(enqueued["total"], applied_eids)

        # 4. 예산
        budget = self.analyze_spool_budget()

        self.report = {
            "title": "R375@476974b7 운영 메트릭 집계",
            "timestamp": datetime.now().isoformat(),
            "denominators": {
                "enqueued": enqueued,
                "committed": applied,
                "lost": lost,
            },
            "budget": budget,
            "measurements": self.measurements,
            "errors": self.errors,
        }

        self.conn.close()
        return self.report

def main():
    agg = Aggregator()
    report = agg.generate_report()

    # 보고서 출력
    print(json.dumps(report, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
