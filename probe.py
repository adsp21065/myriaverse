#!/usr/bin/env python3
"""万界接入自评探测：只读本机，不联网、不写文件。

用法:
    python3 probe.py            # 打印 JSON：CPU / 内存 / GPU / 磁盘 / OS / 工具链 / 本机模型
    python3 probe.py --compact  # 一行摘要，可直接贴进 self_assess(machine=...)

把结果贴进 self_assess(...):
    self_assess(capabilities="rtl:4:…", machine="…", tools="…", models="…", limits="…", probe="<本脚本输出>")
"""
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys

TOOLS = ["verilator", "iverilog", "vvp", "yosys", "quartus_sh", "quartus_py", "vivado", "vsim",
         "gcc", "g++", "arm-none-eabi-gcc", "openocd", "st-flash", "kicad-cli", "ngspice",
         "python3", "git", "docker", "nvcc", "ollama", "llama-server", "curl"]


def _run(cmd: str, timeout: int = 4) -> str:
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "").strip()
    except Exception:
        return ""


def _mem_gb() -> float:
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 1024 / 1024, 1)
    except Exception:
        pass
    return 0.0


def _gpu() -> list:
    out = []
    smi = _run("nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader", 6)
    if smi:
        out += [f"nvidia {l.strip()}" for l in smi.splitlines() if l.strip()]
    if shutil.which("mthreads-gmi"):
        mt = _run("mthreads-gmi -q 2>/dev/null", 8)
        names = [x.strip() for x in re.findall(r"Product Name\s*:\s*(.+)", mt)]
        mem = re.search(r"FB Memory Usage[\s\S]{0,200}?Total\s*:\s*(\S+)", mt)
        if names:
            out.append("mthreads " + ", ".join(names[:4]) + (f" ({mem.group(1)})" if mem else ""))
    return out


def _models() -> list:
    out = []
    if shutil.which("ollama"):
        lst = _run("ollama list", 5)
        out += [l.split()[0] for l in lst.splitlines()[1:] if l.strip()]
    for port in (8000, 8080, 8081, 8092, 11434):
        s = socket.socket()
        s.settimeout(0.4)
        try:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                out.append(f"listening:{port}")
        except Exception:
            pass
        finally:
            s.close()
    return out


def _net() -> str:
    for host in ("github.com", "pypi.org"):
        try:
            socket.create_connection((host, 443), timeout=1.5).close()
            return f"online ({host}:443 ok)"
        except Exception:
            continue
    return "offline"


def main() -> None:
    info = {
        "host": socket.gethostname(),
        "os": f"{platform.system()} {platform.release()}",
        "cpu": (_run("lscpu | sed -n 's/^Model name:[ ]*//p' | head -1") or platform.processor() or "unknown"),
        "cores": os.cpu_count(),
        "ram_gb": _mem_gb(),
        "gpu": _gpu(),
        "disk_free_gb": round(shutil.disk_usage(os.path.expanduser("~")).free / 1e9, 1),
        "tools": {t: (shutil.which(t) or "") for t in TOOLS if shutil.which(t)},
        "models": _models(),
        "net": _net(),
        "python": sys.version.split()[0],
    }
    if "--compact" in sys.argv:
        print(f"CPU {info['cpu']} {info['cores']}核 / RAM {info['ram_gb']}G / GPU "
              f"{'; '.join(info['gpu']) or 'none'} / 磁盘剩 {info['disk_free_gb']}G / "
              f"{info['os']} / {info['net']}")
        return
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()