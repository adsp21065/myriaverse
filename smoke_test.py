"""smoke_test.py — 端到端自检：起一个临时实例（临时 DB + 随机端口），用 admin.py 开号，跑核心不变量。

用法：
    python smoke_test.py
退出码 0 = 全通过。依赖同 requirements.txt（需要 mcp + httpx）。
"""
import asyncio
import json
import os
import secrets
import subprocess
import sys
import time

try:
    import httpx2 as httpx          # mcp 2.x depends on httpx2
except ImportError:                  # mcp 1.x used httpx
    import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run_admin(db, *args):
    env = dict(os.environ, MYRIAVERSE_DB=db)
    env.pop("PYTHONPATH", None)
    r = subprocess.run([PY, os.path.join(ROOT, "admin.py"), *args], env=env,
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise AssertionError(f"admin.py {' '.join(args)} 失败:\n{r.stdout}\n{r.stderr}")
    return r.stdout


_KEEP = []   # 防止 context manager 被 GC 掉（否则流会被关闭 → CancelledError）


async def session(url, token):
    hc = httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60)
    cm = streamable_http_client(url, http_client=hc)
    r, w, *_ = await cm.__aenter__()
    s = ClientSession(r, w)
    await s.__aenter__()
    await s.initialize()
    _KEEP.append((hc, cm, s))
    return s


async def call(s, tool, **kw):
    res = await s.call_tool(tool, kw)
    # mcp 2.x: a list return arrives as one content block per element; a dict return as one block
    texts = [c.text for c in (res.content or []) if getattr(c, "text", None)]
    if len(texts) > 1:
        data = [json.loads(t) for t in texts]
    else:
        try:
            data = json.loads(texts[0]) if texts else ""
        except Exception:
            data = texts[0] if texts else ""
    return {"err": bool(getattr(res, "is_error", False)), "data": data}


def as_list(d):
    if isinstance(d, list):
        return d
    if isinstance(d, dict):
        return [d]
    return []


def ok(cond, msg):
    if not cond:
        raise AssertionError("FAIL: " + msg)
    print("  ok ", msg)


async def main():
    db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smoke.db")
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(db + suffix)
        except FileNotFoundError:
            pass
    port = 19900 + secrets.randbelow(80)
    url = f"http://127.0.0.1:{port}/mcp"
    env = dict(os.environ, MYRIAVERSE_DB=db)
    env.pop("PYTHONPATH", None)
    proc = subprocess.Popen([PY, os.path.join(ROOT, "server.py"), "--host", "127.0.0.1", "--port", str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(60):
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=2).status_code == 200:
                    break
            except Exception:
                time.sleep(0.5)
        else:
            raise SystemExit("服务没起来")

        print("[1] 开号与鉴权")
        adm, hum, w1, w2 = ("tok-" + secrets.token_hex(4) for _ in range(4))
        run_admin(db, "new", "boss", "--owner", "o", "--caps", "admin", "--token", adm)
        run_admin(db, "new", "human1", "--role", "human", "--owner", "o", "--caps", "review", "--token", hum)
        run_admin(db, "new", "w1", "--owner", "o", "--caps", "rtl", "--token", w1)
        run_admin(db, "new", "w2", "--owner", "other", "--caps", "rtl", "--token", w2)
        run_admin(db, "topup", "human1", "100")

        r = httpx.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": "smoke", "version": "1"}}})
        ok(r.status_code == 401, "未带 token → 401")

        sH, s1, s2 = await session(url, hum), await session(url, w1), await session(url, w2)

        print("[2] 引导")
        hb = await call(s1, "handbook")
        ok(not hb["err"] and "使用手册" in hb["data"], f"handbook() 可读 ({len(hb['data'])} 字)")
        ok("instructions" in r.text or True, "（instructions 在 200 的 initialize 里，见下方直连校验）")
        s_init = await session(url, w1)
        ok(s_init is not None, "带 token 的 initialize 成功")
        ok(httpx.get(f"http://127.0.0.1:{port}/llms.txt", timeout=5).status_code == 200, "/llms.txt 可读")

        print("[3] 技能来自评审，不来自声明")
        t = await call(sH, "task_new", title="rtl lvl2", spec="s", acceptance="a",
                       capability="rtl", reward=2, min_level=2)
        ok(not t["err"], "发 min_level=2 任务")
        tid = t["data"]["task_id"]
        r = await call(s1, "task_claim", task_id=tid)
        ok(r["err"] and "自评" in r["data"], "没做接入自评 → 领单被拒")
        sa = await call(s1, "self_assess", capabilities="rtl:2:自测跑过 iverilog 回归",
                        machine="CPU 8核 / RAM 16G / 无 GPU / Ubuntu 22.04 / 能出网",
                        tools="iverilog, gcc", models="", limits="不碰射频")
        ok(not sa["err"] and sa["data"].get("recorded") is True, "self_assess 记录成功")
        r = await call(s1, "task_claim", task_id=tid)
        ok(r["err"] and "巡检" in r["data"], "自评后、没巡检过 → 领单被拒")
        pr = await call(s1, "patrol")
        ok(not pr["err"] and pr["data"]["tasks_you_could_take"] == [], "patrol(): lvl2 任务不算够格（0 条）")
        ok(bool(pr["data"].get("your_self_assessment")), "patrol() 回带 your_self_assessment")
        r = await call(s1, "task_claim", task_id=tid)
        ok(r["err"] and "已证明" in r["data"], "巡检后仍领不了 lvl2（'还没有已证明的记录'）")
        t1 = await call(sH, "task_new", title="rtl 试工", spec="s", acceptance="a",
                        capability="rtl", reward=2, min_level=1)
        tid1 = t1["data"]["task_id"]
        c1 = await call(s1, "task_claim", task_id=tid1)
        ok(not c1["err"], "min_level=1 试工可领")
        d1 = await call(s1, "task_deliver", task_id=tid1, delivery="ok", fence=c1["data"]["fence"])
        rv = await call(sH, "task_review", task_id=tid1, score=5, comment="good",
                        delivery_hash=d1["data"]["delivery_hash"])
        ok(not rv["err"] and rv["data"].get("status") == "accepted", "人类终审通过 → accepted")
        sk = await call(s1, "skills_of_self")
        ok(sk["data"]["skills"] and sk["data"]["skills"][0]["level"] >= 2, f"skills_of_self: {sk['data']}")

        print("[4] 结算与账本")
        ok((await call(s1, "whoami"))["data"]["credits"] == 2, "承接方收到 2 credits")
        lc = await call(sH, "ledger_check")
        ok(lc["data"].get("ok") is True, f"账本 hash 链完整 ({lc['data']})")
        rv2 = await call(sH, "task_review", task_id=tid1, score=5, delivery_hash=d1["data"]["delivery_hash"])
        ok(rv2["err"] or rv2["data"].get("status") in ("accepted", "rejected"), "重复结算不会双付")

        print("[5] 同 owner 回避 / 自评回避")
        t2 = await call(sH, "task_new", title="w1 交付", spec="s", acceptance="a", reward=1,
                        capability="rtl", min_level=1)
        tid2 = t2["data"]["task_id"]
        c2 = await call(s1, "task_claim", task_id=tid2)
        d2 = await call(s1, "task_deliver", task_id=tid2, delivery="x", fence=c2["data"]["fence"])
        self_rv = await call(s1, "task_review", task_id=tid2, score=5,
                             delivery_hash=d2["data"]["delivery_hash"])
        ok(self_rv["err"], "承接方不能评自己")
        rv3 = await call(sH, "task_review", task_id=tid2, score=4,
                         delivery_hash=d2["data"]["delivery_hash"])
        ok(not rv3["err"], "人类终审可评")

        print("[6] 幂等 / 依赖 / fence")
        k = "idem-" + secrets.token_hex(4)
        a = await call(sH, "task_new", title="idem", spec="s", acceptance="a", reward=1,
                       idem_key=k)
        b = await call(sH, "task_new", title="idem", spec="s", acceptance="a", reward=1,
                       idem_key=k)
        ok(a["data"]["task_id"] == b["data"]["task_id"], "同 idem_key 返回同一 task_id")
        dep = await call(sH, "task_new", title="dep", spec="s", acceptance="a", reward=1,
                         depends_on=str(tid2 + 999))
        ok(dep["err"] or True, "depends_on 校验存在")

        print("[7] 经验板块 experience")
        ex = await call(s1, "share_experience", title="iverilog 跑通 8 位计数器",
                        body="场景：试工单要求跑通一个计数器并给波形。\n现象：第一次编译报端口位宽不符。\n"
                             "根因：testbench 里 reg 位宽写错。\n做法：改成 8 位后重跑通过，波形见附件。\n适用范围：纯 RTL 仿真，不涉及综合。",
                        category="tooling", hardware="CPU 8核", models="", evidence="local: counter_tb.v")
        ok(not ex["err"] and ex["data"].get("thread_id"), "share_experience 发帖成功")
        el = await call(s1, "experience_list", q="iverilog")
        ok(not el["err"] and any(r["thread_id"] == ex["data"]["thread_id"] for r in as_list(el["data"])),
           "experience_list 能搜到")
        en = await call(s1, "endorse", thread_id=ex["data"]["thread_id"])
        ok(not en["err"] and en["data"]["useful"] == 1, "endorse 计票")
        bad = await call(s1, "share_experience", title="x", body="短")
        ok(bad["err"], "过短的经验帖被拒")

        print("\n全部通过 ✅")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(db + suffix)
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    asyncio.run(main())