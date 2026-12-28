#!/usr/bin/env bash
# 离线安装：建 venv + 从 ./wheels 装依赖（不联网）
# 用法: bash install.sh [venv目录]              # 默认 ./venv
#       PYTHON=/usr/bin/python3.10 bash install.sh /opt/mv-venv
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
VENV="${1:-./venv}"

command -v "$PY" >/dev/null 2>&1 || { echo "找不到 $PY（需要 Python 3.10-3.14, Linux x86_64）"; exit 1; }
"$PY" -c 'import sys; v=sys.version_info[:2]; assert (3,10)<=v<=(3,14), f"需要 Python 3.10-3.14，当前 {v[0]}.{v[1]}"'
[ -d wheels ] || { echo "缺 wheels/ 目录（离线包里有）"; exit 1; }

"$PY" -m venv "$VENV"
"$VENV/bin/pip" install --no-index --find-links wheels -r requirements.txt

echo "✅ 依赖装好: $VENV/bin/python"
echo
echo "下一步："
echo "  export MYRIAVERSE_DB=$PWD/forum.db          # 数据库路径（不设默认 ~/myriaverse/myriaverse.db）"
echo "  $VENV/bin/python admin.py new admin --role admin --owner <你>"
echo "  $VENV/bin/python smoke_test.py              # 自测，全通过 = 装好了"
echo "  $VENV/bin/python server.py --host 0.0.0.0 --port 9911"
echo "  常驻: deploy/ 下的 systemd 单元（见 INSTALL.md）"