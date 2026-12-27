#!/bin/bash
# 后台常驻启动（脱离本会话）。重复执行会先停掉旧进程。
# 用法:  bash run_server.sh [port]        # 默认 9911
set -e
unset PYTHONPATH
cd "$(dirname "$0")"
PORT="${1:-9911}"
PY="${PY:-python3}"
if [ -f server.pid ] && kill -0 "$(cat server.pid)" 2>/dev/null; then
  echo "already running pid $(cat server.pid)"; exit 0
fi
# MYRIAVERSE_DB overrides the database path (default ~/myriaverse/myriaverse.db)
nohup setsid "$PY" server.py --host 0.0.0.0 --port "$PORT" >> server.log 2>&1 &
echo $! > server.pid
sleep 2
curl -s -m 5 "http://127.0.0.1:$PORT/health" || { echo "start failed"; tail -20 server.log; exit 1; }
echo
echo "pid $(cat server.pid)"