#!/usr/bin/env bash
# 在能上网的机器上制作离线安装包：镜像 + compose + 安装脚本，拷到内网服务器解压即可安装。
#
#   bash deploy/enterprise/make-offline-bundle.sh ghcr.io/alison-xx/octop-bot:nas-1.0.8 [输出目录]
#
# 镜像架构需与内网服务器一致（x86_64 用 linux/amd64）。需要时先
#   docker pull --platform linux/amd64 <镜像>
set -euo pipefail

IMAGE="${1:?用法: make-offline-bundle.sh <镜像> [输出目录]}"
OUT="${2:-.}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TAG="${IMAGE##*:}"
NAME="octop-bot-enterprise-${TAG}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull "$IMAGE"
ARCH="$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$IMAGE")"
mkdir -p "$WORK/$NAME"
echo "导出镜像 $IMAGE（$ARCH）…"
docker save "$IMAGE" | gzip -1 > "$WORK/$NAME/image.tar.gz"
cp "$HERE/docker-compose.yml" "$HERE/.env.example" "$HERE/install.sh" "$WORK/$NAME/"
mkdir -p "$WORK/$NAME/desktop"
cp "$HERE"/desktop/* "$WORK/$NAME/desktop/"
printf '%s\n' "$IMAGE" > "$WORK/$NAME/IMAGE"
printf '%s\n' "$ARCH" > "$WORK/$NAME/ARCH"
(cd "$WORK/$NAME" && shasum -a 256 image.tar.gz > image.tar.gz.sha256)
mkdir -p "$OUT"
tar -C "$WORK" -czf "$OUT/$NAME.tar.gz" "$NAME"
echo "离线安装包: $OUT/$NAME.tar.gz"
