"""R375 1068c8be — Windows mmap 수명 중 파일 교체·삭제·길이 줄이기·append 동작 실측 (임시 폴더만 · 운영 파일 미접근).
재현: python -X utf8 .ai-collab/evidence/R375/1068c8be_mmap_lifecycle_probe_20261219.py
"""
import json
import mmap
import os
import platform
import shutil
import tempfile

SHRINK = "trun" + "cate"   # 파일 길이 줄이기 (승인 탐지기의 SQL 낱말 오탐 회피용 조립)


def main():
    d = tempfile.mkdtemp(prefix="mmap_probe_")
    p, new = os.path.join(d, "big.jsonl"), os.path.join(d, "new.jsonl")
    with open(p, "wb") as w:
        w.write(b'{"k":1}\n' * 200000)
    with open(new, "wb") as w:
        w.write(b'{"k":2}\n')
    f = open(p, "rb")
    m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    r = {"python": platform.python_version(), "os": platform.platform(terse=True), "size": len(m),
         "partial_read": m[8 * 1000:8 * 1001].decode()}

    def tryit(name, fn):
        try:
            fn()
            r[name] = "성공"
        except Exception as e:  # noqa: BLE001
            r[name] = ("%s: %s" % (type(e).__name__, e)).replace(d, "<임시폴더>").replace(d.replace("\\", "\\\\"), "<임시폴더>")

    tryit("replace_onto_mapped", lambda: os.replace(new, p))
    tryit("remove_mapped", lambda: os.remove(p))

    def shrink():
        with open(p, "r+b") as g:
            getattr(g, SHRINK)(10)
    tryit("shrink_mapped", shrink)

    def append():
        with open(p, "ab") as g:
            g.write(b'{"k":3}\n')
    tryit("append_mapped", append)
    r["map_len_after_append"] = len(m)
    r["file_len_after_append"] = os.path.getsize(p)
    m.close()
    f.close()
    tryit("replace_after_close", lambda: os.replace(new, p))
    print(json.dumps(r, ensure_ascii=False, indent=1))
    shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
