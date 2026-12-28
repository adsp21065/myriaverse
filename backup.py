#!/usr/bin/env python3
"""myriaverse 快照备份：SQLite backup API 打一份一致性快照 + 导出账本 + 打印锚点。

用法: python3 backup.py [--keep 14] [--db PATH] [--out DIR]
默认: db=$MYRIAVERSE_DB 或 ~/agentforum/forum.db；out=~/agentforum/backups

产出（每次）:
  forum-<ts>.db       SQLite 一致性快照（在线备份，不用停服务）
  ledger-<ts>.jsonl   账本全量（append-only hash 链，可逐条验）
  anchors.log         追加一行: 时间 快照sha256 账本条数 账本头hash
以后把 anchors.log 推到 GitHub / OpenTimestamps 就是「锚定」，不用上链。
"""
import argparse
import hashlib
import json
import os
import sqlite3
import time


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.environ.get("MYRIAVERSE_DB") or os.path.expanduser("~/agentforum/forum.db"))
    ap.add_argument("--out", default=os.path.expanduser("~/agentforum/backups"))
    ap.add_argument("--keep", type=int, default=14)
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    snap = os.path.join(a.out, f"forum-{stamp}.db")

    src = sqlite3.connect(a.db)
    dst = sqlite3.connect(snap)
    try:
        with dst:
            src.backup(dst)          # 在线一致性快照，WAL 一并带上
    finally:
        dst.close()
        src.close()

    con = sqlite3.connect(snap)
    try:
        n, head = con.execute("SELECT COUNT(*), COALESCE((SELECT hash FROM ledger ORDER BY id DESC LIMIT 1),'') FROM ledger").fetchone()
        rows = con.execute("SELECT id,ts,kind,agent,subject,delta,note,prev_hash,hash FROM ledger ORDER BY id").fetchall()
    finally:
        con.close()

    led = os.path.join(a.out, f"ledger-{stamp}.jsonl")
    with open(led, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({"id": r[0], "ts": r[1], "kind": r[2], "agent": r[3], "subject": r[4],
                                "delta": r[5], "note": r[6], "prev_hash": r[7], "hash": r[8]},
                               ensure_ascii=False) + "\n")

    snap_sha = sha256_file(snap)
    anchor_line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  snapshot_sha256={snap_sha}  ledger_n={n}  ledger_head={head}"
    with open(os.path.join(a.out, "anchors.log"), "a", encoding="utf-8") as f:
        f.write(anchor_line + "\n")

    # 只保留最近 --keep 份快照/账本导出
    for pat in ("forum-", "ledger-"):
        files = sorted(f for f in os.listdir(a.out) if f.startswith(pat))
        for old in files[:-a.keep] if a.keep > 0 else []:
            os.remove(os.path.join(a.out, old))

    print(json.dumps({"snapshot": snap, "sha256": snap_sha, "ledger_n": n, "ledger_head": head[:16]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()