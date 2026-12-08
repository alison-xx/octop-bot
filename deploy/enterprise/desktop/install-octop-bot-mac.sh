#!/usr/bin/env bash
# 静默安装 Octop Bot 桌面端，并预置公司服务器（macOS，需要 sudo）。
#
#   sudo bash install-octop-bot-mac.sh --dmg Octop-Bot-1.0.8-mac-arm64.dmg \
#        --server https://octop.corp.example --name "示例公司"
#
#   --unlocked     员工可以切换到其他服务器或本机（默认锁定只连公司服务器）
#   --config-only  只写预配置文件（已装好的电脑）
#
# 预配置文件写到 /Library/Application Support/Octop Bot/octop-enterprise.json。
# 用 MDM 分发时，也可以只下发这个文件，再用 MDM 安装应用。
set -euo pipefail

DMG="" SERVER="" NAME="" LOCK=true CONFIG_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dmg) DMG="$2"; shift 2 ;;
    --server) SERVER="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --unlocked) LOCK=false; shift ;;
    --config-only) CONFIG_ONLY=1; shift ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
[ -n "$SERVER" ] || { echo "需要 --server https://…" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || { echo "请用 sudo 运行" >&2; exit 1; }

DIR="/Library/Application Support/Octop Bot"
mkdir -p "$DIR"
case "$SERVER" in
  http://*|https://*) ;;
  *) echo "--server 必须是 http(s):// 地址" >&2; exit 2 ;;
esac
ORIGIN="$(printf '%s' "$SERVER" | sed -E 's#^(https?://[^/?#]+).*#\1#')"
json_string() { printf '"%s"' "$(printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g')"; }
{
  printf '{\n  "server": %s,\n' "$(json_string "$ORIGIN")"
  [ -z "$NAME" ] || printf '  "name": %s,\n' "$(json_string "$NAME")"
  printf '  "lock": %s\n}\n' "$LOCK"
} > "$DIR/octop-enterprise.json"
chmod 644 "$DIR/octop-enterprise.json"
echo "已写入 $DIR/octop-enterprise.json"

if [ "$CONFIG_ONLY" = 0 ]; then
  [ -n "$DMG" ] || { echo "需要 --dmg <安装包>，或用 --config-only" >&2; exit 2; }
  MOUNT="$(mktemp -d)"
  hdiutil attach -nobrowse -quiet -mountpoint "$MOUNT" "$DMG"
  trap 'hdiutil detach -quiet "$MOUNT" || true' EXIT
  rm -rf "/Applications/Octop Bot.app"
  ditto "$MOUNT/Octop Bot.app" "/Applications/Octop Bot.app"
  echo "Octop Bot 已安装到 /Applications"
fi
