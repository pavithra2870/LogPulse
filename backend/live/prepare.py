"""One-time preparation for the live system (about 3 minutes):   python -m backend.live.prepare

Builds live.db, the cluster's memory on disk:
  blocks    when each block was created, which folder and job it belongs to
  copies    which server received each copy, and when
  problems  every problem line in the log
  deletes   delete requests per minute and folder
  minutes   new blocks / log lines per minute, and the byte position in HDFS.log
Every row carries its time, so tools can ask "what was known by 07:47?" and never see the future.
Labels are NOT stored here.
"""
import json
import re
import sqlite3
import time
from collections import Counter

import pandas as pd

from backend import config
from backend.data.hdfs_pipeline import classify

DB = config.HDFS_OUT / "live.db"
KIND = {"E7": "write_error", "E8": "write_error", "E10": "write_error", "E12": "write_error", "E14": "write_error",
        "E20": "delete_error", "E27": "unexpected_copy", "E28": "unexpected_copy", "E13": "empty_packet",
        "E17": "copy_failed", "E29": "copy_failed"}
JOB = re.compile(rb"_?(?:task|job)_(\d{12}_\d{4})")


def stamp(b):
    """b'081111 074233' -> '2008-11-11 07:42:33'"""
    s = b.decode()
    return f"20{s[0:2]}-{s[2:4]}-{s[4:6]} {s[7:9]}:{s[9:11]}:{s[11:13]}"


def block_id(s):
    i = s.find(b"blk_")
    if i < 0:
        return None
    j = i + 5
    while j < len(s) and 48 <= s[j] <= 57:
        j += 1
    return s[i:j]


def folder_job(s):
    path = s.split(b"allocateBlock: ", 1)[1].split(b" blk_")[0].rstrip(b". ")
    job = JOB.search(path)
    return "/".join(path.decode("utf8", "replace").split("/")[:4]), job.group(1).decode() if job else None


def main():
    t0 = time.time()
    DB.unlink(missing_ok=True)
    db = sqlite3.connect(DB)
    db.executescript("""
        pragma journal_mode=off; pragma synchronous=off;
        create table blocks(id integer primary key, block text, created text, folder text, job text, third_copy text);
        create table copies(block_id integer, server text, t text);
        create table problems(t text, block_id integer, kind text, event text, level text, message text);
        create table deletes(minute text, folder text, n integer);
        create table minutes(minute text primary key, lines integer, new_blocks integer, offset integer);
    """)
    ids, got, third, folder_of = {}, Counter(), [], {}
    copies, problems, blocks, dels = [], [], [], Counter()
    lines, new, offset_at = Counter(), Counter(), {}

    def flush():
        db.executemany("insert into blocks(id,block,created,folder,job) values(?,?,?,?,?)", blocks)
        db.executemany("insert into copies values(?,?,?)", copies)
        db.executemany("insert into problems values(?,?,?,?,?,?)", problems)
        blocks.clear(); copies.clear(); problems.clear()

    pos = 0
    with open(config.HDFS_LOG, "rb", buffering=1 << 22) as fh:
        for s in fh:
            m = s[:11]
            if m not in offset_at:
                offset_at[m] = pos
            pos += len(s)
            lines[m] += 1
            e = classify(s)
            if e in ("E5", "E9", "E22", "E23") or e in KIND:
                blk = block_id(s)
                n = ids.get(blk)
                if n is None:
                    n = ids[blk] = len(ids) + 1
                if e == "E5":
                    copies.append((n, s[s.rfind(b"dest: /") + 7:].split(b":", 1)[0].decode(), stamp(s[:13])))
                elif e == "E9":
                    got[n] += 1
                    if got[n] == 3:
                        third.append((stamp(s[:13]), n))
                        del got[n]
                elif e == "E22":
                    f, j = folder_job(s)
                    folder_of[n] = f
                    blocks.append((n, blk.decode(), stamp(s[:13]), f, j))
                    new[m] += 1
                elif e == "E23":
                    dels[(m, folder_of.get(n))] += 1
                else:
                    p = s.split(b" ", 5)
                    problems.append((stamp(s[:13]), n, KIND[e], e, p[3].decode(), p[5].decode("utf8", "replace").strip()[:300]))
                if len(copies) > 60000:
                    flush()
    flush()
    db.executemany("update blocks set third_copy=? where id=?", third)
    full = lambda m: stamp(m + b"00")
    db.executemany("insert into deletes values(?,?,?)", [(full(m), f, n) for (m, f), n in dels.items()])
    db.executemany("insert into minutes values(?,?,?,?)", [(full(m), lines[m], new[m], offset_at[m]) for m in offset_at])
    db.executescript("""create index b1 on blocks(block); create index b2 on blocks(created); create index b3 on blocks(folder); create index c1 on copies(block_id); create index c2 on copies(t);
                        create index p1 on problems(t); create index p2 on problems(block_id); create index d1 on deletes(minute); analyze;""")
    db.commit()
    db.close()
    print(f"live.db ready: {len(ids):,} blocks, {pos:,} bytes read, {DB.stat().st_size / 1e6:.0f} MB, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
