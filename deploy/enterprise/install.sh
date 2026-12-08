#!/usr/bin/env bash
# 在内网服务器上安装或升级 Octop Bot 企业版（不需要外网）。在解压后的离线包目录里运行：
#
#   sudo bash install.sh                     # 首次安装：导入镜像、生成 .env、启动
#   sudo bash install.sh --license 公司.lic  # 同时安装许可证
#
# 升级：解压新版本离线包，把旧目录的 .env 和 data/ 拷过来（或保持 OCTOP_BOT_DATA 指向原目录），再运行本脚本。
set -euo pipefail

LICENSE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --license) LICENSE="${2:?--license 后面跟许可证文件}"; shift 2 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
if [ -n "$LICENSE" ]; then
  [ -f "$LICENSE" ] || { echo "找不到许可证文件: $LICENSE" >&2; exit 2; }
  LICENSE="$(cd "$(dirname "$LICENSE")" && pwd)/$(basename "$LICENSE")"
fi
cd "$(dirname "${BASH_SOURCE[0]}")"

command -v docker >/dev/null || { echo "需要先安装 Docker（含 docker compose 插件）" >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "需要 docker compose 插件" >&2; exit 1; }

IMAGE="$(cat IMAGE)"
if [ -f image.tar.gz ]; then
  if [ -f image.tar.gz.sha256 ]; then
    if command -v sha256sum >/dev/null; then sha256sum -c image.tar.gz.sha256; else shasum -a 256 -c image.tar.gz.sha256; fi
  fi
  echo "导入镜像 $IMAGE …"
  gunzip -c image.tar.gz | docker load
fi

if [ ! -f .env ]; then
  cp .env.example .env
  # head 关闭管道时 tr 收到 SIGPIPE；pipefail 下要吞掉这个退出码
  PASSWORD="Ob$( (LC_ALL=C tr -dc 'A-HJ-NP-Za-km-z2-9' </dev/urandom || true) | head -c 14)7"
  sed -i.bak "s|^OCTOP_ADMIN_PASSWORD=.*|OCTOP_ADMIN_PASSWORD=${PASSWORD}|" .env && rm -f .env.bak
  echo "已生成 .env，管理员初始密码: ${PASSWORD}（登录后请修改）"
fi
sed -i.bak "s|^OCTOP_BOT_IMAGE=.*|OCTOP_BOT_IMAGE=${IMAGE}|" .env && rm -f .env.bak

docker compose up -d
PORT="$(grep -E '^OCTOP_BOT_PORT=' .env | cut -d= -f2)"
PORT="${PORT:-8090}"
echo "等待服务启动…"
for _ in $(seq 1 90); do
  if curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null || { echo "服务没有起来，查看: docker compose logs bot" >&2; exit 1; }

if [ -n "$LICENSE" ]; then
  docker compose exec -T bot octop enterprise license install - < "$LICENSE"
fi
docker compose exec -T bot octop enterprise license status
echo "完成。员工访问 http://<本机内网地址>:${PORT}"
